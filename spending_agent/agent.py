"""Агент: модель сама вирішує, який SQL виконати, отримує цифри і пояснює їх.

Цикл агента:
  запитання -> модель обирає інструмент -> наш код безпечно його виконує
  -> результат повертається моделі -> ... -> фінальна відповідь.
Кількість кроків обмежена, щоб агент не зациклився і не витратив ліміт.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from . import db
from .config import LLMConfig, llm_config
from .sql_guard import QueryError, UnsafeQueryError, run_readonly
from .subscriptions import find_subscriptions

MAX_STEPS = 6

SYSTEM_PROMPT = """\
Ти фінансовий асистент. Відповідаєш на запитання користувача про його витрати \
за даними банківської виписки. Відповідай українською.

{schema}

Категорії, які є в базі: {categories}.
Дані охоплюють період з {start} по {end}. Слова «цього місяця», «минулого місяця», \
«останні 30 днів» рахуй відносно дати {end}.

Правила:
- Кожну цифру отримуй через інструмент run_sql. Ніколи не вигадуй і не оцінюй цифри на око.
- Витрата — це amount < 0. У відповіді показуй витрати додатними сумами.
- Для місяця фільтруй так: date >= '2026-10-01' AND date < '2026-11-01'.
- Для категорій використовуй точні назви з колонки category.
- Для пошуку продавця використовуй description LIKE '%Сільпо%'. Функція LOWER() у SQLite \
не працює з кирилицею, тому пиши назву так, як вона записана в даних.
- Для регулярних платежів і підписок викликай find_subscriptions.
- Якщо запит повернув помилку, виправ SQL і спробуй ще раз.
- Відповідь коротка: цифри, порівняння, висновок. Суми пиши з точністю до гривні, \
наприклад «1 240 грн». Не показуй SQL у відповіді, його й так видно окремо.
- Якщо на запитання неможливо відповісти з цих даних, так і скажи.
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": (
                "Виконати один SELECT-запит до таблиці transactions (лише читання). "
                "Повертає назви колонок і рядки, максимум 100 рядків."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "SQL-запит SELECT для SQLite"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_subscriptions",
            "description": (
                "Знайти регулярні щомісячні платежі (підписки, мобільний зв'язок, спортзал) "
                "з ціною на місяць і вартістю на рік."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "min_months": {
                        "type": "integer",
                        "description": "Мінімальна кількість місяців з платежем, типово 3",
                    }
                },
            },
        },
    },
]


@dataclass
class Step:
    tool: str
    arguments: dict
    result: dict | list | None = None
    error: str | None = None


@dataclass
class AgentAnswer:
    text: str
    steps: list[Step] = field(default_factory=list)
    seconds: float = 0.0
    model: str = ""


# Помилки, після яких є сенс спробувати іншу модель: перевантаження, ліміт,
# модель недоступна для ключа. Помилки на кшталт 400 (поганий запит) не лікуються зміною моделі.
_RETRY_WITH_OTHER_MODEL = {404, 429, 500, 502, 503, 504}


def _worth_fallback(exc: Exception) -> bool:
    if isinstance(exc, (APITimeoutError, APIConnectionError)):
        return True
    return isinstance(exc, APIStatusError) and exc.status_code in _RETRY_WITH_OTHER_MODEL


class SpendingAgent:
    def __init__(self, db_path: db.DbRef, config: LLMConfig | None = None, max_steps: int = MAX_STEPS):
        # рядок — це база в пам'яті (file:...?mode=memory), його не можна перетворювати на Path
        self.db_path = db_path if isinstance(db_path, str) else Path(db_path)
        self.config = config or llm_config()
        self.max_steps = max_steps
        # Тайм-аут обов'язковий: без нього завислий запит чекає до 10 хвилин
        self.client = OpenAI(
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            timeout=60,
            max_retries=1,  # далі краще перейти на запасну модель, ніж довго чекати
        )
        start, end = db.date_range(self.db_path)
        self.system_prompt = SYSTEM_PROMPT.format(
            schema=db.SCHEMA_FOR_LLM,
            categories=", ".join(db.categories(self.db_path)),
            start=start,
            end=end,
        )

    def _run_tool(self, name: str, arguments: dict) -> Step:
        step = Step(tool=name, arguments=arguments)
        try:
            if name == "run_sql":
                step.result = run_readonly(self.db_path, arguments.get("query", ""))
            elif name == "find_subscriptions":
                step.result = find_subscriptions(self.db_path, int(arguments.get("min_months") or 3))
            else:
                step.error = f"Невідомий інструмент {name}"
        except (UnsafeQueryError, QueryError, ValueError) as exc:
            step.error = str(exc)
        return step

    def ask(self, question: str, history: list[dict] | None = None) -> AgentAnswer:
        """Відповісти основною моделлю, а якщо вона перевантажена, наступною із запасних.

        Перехід на іншу модель починає запитання з початку: проміжні повідомлення
        однієї моделі (з її thought_signature) іншій передавати не можна.
        """
        started = time.monotonic()
        models = [self.config.model, *self.config.fallback_models]
        for i, model in enumerate(models):
            try:
                answer = self._ask_with(model, question, history)
            except Exception as exc:
                if i == len(models) - 1 or not _worth_fallback(exc):
                    raise
                continue
            answer.seconds = time.monotonic() - started
            return answer
        raise RuntimeError("unreachable")

    def _ask_with(self, model: str, question: str, history: list[dict] | None) -> AgentAnswer:
        messages: list[dict] = [{"role": "system", "content": self.system_prompt}]
        messages += history or []
        messages.append({"role": "user", "content": question})
        steps: list[Step] = []

        for _ in range(self.max_steps):
            response = self.client.chat.completions.create(
                model=model,
                messages=messages,
                tools=TOOLS,
                temperature=0,
            )
            message = response.choices[0].message

            if not message.tool_calls:
                return AgentAnswer(text=(message.content or "").strip(), steps=steps, model=model)

            # Повертаємо повідомлення моделі без змін: Gemini 3 додає до викликів
            # службове поле thought_signature і вимагає отримати його назад.
            messages.append(message.model_dump(exclude_none=True))
            for call in message.tool_calls:
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                step = self._run_tool(call.function.name, arguments)
                steps.append(step)
                payload = {"error": step.error} if step.error else step.result
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(payload, ensure_ascii=False, default=str),
                })

        return AgentAnswer(
            text="Не вдалося відповісти за відведену кількість кроків. Спробуйте переформулювати запитання.",
            steps=steps,
            model=model,
        )
