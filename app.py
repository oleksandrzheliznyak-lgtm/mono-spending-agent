"""Вебчат: запуск командою `streamlit run app.py`."""
from __future__ import annotations

import uuid

import pandas as pd
import streamlit as st
from openai import APIError, RateLimitError

from spending_agent import db
from spending_agent.agent import SpendingAgent
from spending_agent.config import ConfigError, data_mode, db_path, setting
from spending_agent.demo_data import ensure_demo_db
from spending_agent.mono_loader import MonoError, fetch_statement

st.set_page_config(page_title="Mono Spending Agent", page_icon="💳", layout="centered")

# Підпис біля кнопки » , яка відкриває бічну панель: інакше її легко не помітити
st.markdown(
    """<style>
    [data-testid="stExpandSidebarButton"] {
        width: auto !important; padding: 0 12px 0 6px !important; gap: 4px;
        border: 1px solid #ff5a5f; border-radius: 999px;
    }
    [data-testid="stExpandSidebarButton"]::after {
        content: "Підключити API"; font-size: 14px; font-weight: 600; white-space: nowrap;
    }
    </style>""",
    unsafe_allow_html=True,
)

MAX_QUESTIONS = int(setting("MAX_QUESTIONS_PER_SESSION", "15") or 15)
DEMO_EXAMPLES = [
    "Скільки я витратив у листопаді і як це порівняно з жовтнем?",
    "Які в мене регулярні підписки і скільки вони коштують на рік?",
    "Що було незвичного в моїх витратах?",
    "На що я витрачаю найбільше на вихідних?",
]
REAL_EXAMPLES = [
    "На що я витратив найбільше за останні 30 днів?",
    "Які в мене регулярні платежі?",
    "Яка моя найбільша покупка за цей період?",
    "Скільки я витрачаю в середньому за день?",
]


@st.cache_resource(show_spinner=False)
def load_agent(mode: str) -> SpendingAgent:
    path = db_path(mode)
    if mode == "demo":
        ensure_demo_db(path)
    elif not path.exists():
        raise ConfigError(
            "Немає бази з вашими транзакціями. Запустіть: python -m spending_agent.mono_loader"
        )
    return SpendingAgent(path)


def forget_my_data() -> None:
    """Закрити базу в пам'яті: після цього виписки більше ніде немає."""
    keeper = st.session_state.pop("my_keeper", None)
    if keeper is not None:
        keeper.close()
    for key in ("my_agent", "my_count"):
        st.session_state.pop(key, None)


def load_my_data(token: str, days: int) -> None:
    forget_my_data()
    with st.status("Завантажую виписку з monobank…", expanded=True) as status:
        rows = fetch_statement(token, days, progress=status.write)
        if not rows:
            raise MonoError("За цей період на основній гривневій картці немає операцій.")
        ref, keeper = db.memory_db(f"mono_{uuid.uuid4().hex}")
        db.insert_transactions(keeper, rows)
        st.session_state.my_keeper = keeper
        st.session_state.my_agent = SpendingAgent(ref)
        st.session_state.my_count = len(rows)
        status.update(label=f"Завантажено {len(rows)} операцій", state="complete", expanded=False)


# ---------- Бічна панель: перемикач на власні дані ----------
with st.sidebar:
    use_mine = st.toggle("Спробувати на своїй виписці monobank", key="use_mine")
    if use_mine:
        st.warning(
            "**Перш ніж вводити токен:**\n"
            "- Токен і виписка живуть лише в пам'яті цієї вкладки: без файлів і без бази "
            "на сервері. Закрили вкладку, і їх немає.\n"
            "- Для відповідей потрібні рядки виписки (дата, продавець, сума), тому вони "
            "надсилаються моделі **Google Gemini**. На безкоштовному тарифі Google може "
            "використовувати ці дані для покращення своїх моделей.\n"
            "- Токен monobank дає доступ лише на читання: з ним не можна переказати гроші. "
            "Відкликати його можна будь-коли на api.monobank.ua.\n\n"
            "Якщо це вам не підходить, запустіть проєкт локально з моделлю Ollama "
            "(інструкція в README)."
        )
        with st.form("token_form", clear_on_submit=True):
            token = st.text_input(
                "Токен з api.monobank.ua", type="password", placeholder="u…"
            )
            days = st.radio(
                "Період",
                options=[31, 90],
                format_func=lambda d: "1 місяць (швидко)" if d == 31 else "3 місяці (≈2 хв)",
                horizontal=True,
            )
            agreed = st.checkbox("Розумію, що виписка піде в Gemini")
            submitted = st.form_submit_button("Завантажити", type="primary")
        if submitted:
            if not token.strip():
                st.error("Вставте токен.")
            elif not agreed:
                st.error("Поставте позначку, що погоджуєтесь.")
            else:
                try:
                    load_my_data(token, days)
                except MonoError as exc:
                    st.error(str(exc))
                except Exception:
                    # Без деталей: у тексті винятку з HTTP-клієнта може бути заголовок з токеном
                    st.error("Не вдалося завантажити виписку. Спробуйте ще раз за хвилину.")
                del token
        if "my_agent" in st.session_state:
            st.success(f"Ваша виписка в пам'яті: {st.session_state.my_count} операцій.")
            if st.button("Забути мої дані"):
                forget_my_data()
                st.rerun()
    else:
        forget_my_data()

# ---------- Який режим зараз ----------
if use_mine and "my_agent" in st.session_state:
    active = "mine"
elif use_mine:
    active = "waiting"
else:
    active = data_mode()

if st.session_state.get("active") != active:
    st.session_state.active = active
    st.session_state.messages = []

st.title("💳 Mono Spending Agent")
if active == "demo":
    st.caption(
        "ШІ-агент відповідає на запитання про витрати за банківською випискою. "
        "**Це демо на вигаданих даних** (червень–листопад 2026). Свою виписку можна "
        "підключити на бічній панелі. Під кожною відповіддю видно SQL, який виконав агент."
    )
elif active == "mine":
    st.caption("**Ваша виписка monobank.** Дані лише в пам'яті цієї вкладки.")
elif active == "waiting":
    st.info("Вставте токен monobank на бічній панелі ліворуч, щоб запитувати про свої витрати.")
    st.stop()
else:
    st.caption("Режим ваших даних з monobank (локальний файл).")

try:
    agent = st.session_state.my_agent if active == "mine" else load_agent(active)
except ConfigError as exc:
    st.error(str(exc))
    st.stop()

st.session_state.setdefault("messages", [])
st.session_state.setdefault("asked", 0)


def render_steps(steps: list[dict]) -> None:
    if not steps:
        return
    with st.expander(f"Як агент це порахував ({len(steps)} крок.)"):
        for step in steps:
            if step["tool"] == "run_sql":
                st.code(step["arguments"].get("query", ""), language="sql")
            else:
                st.markdown(f"Інструмент `{step['tool']}`")
            if step["error"]:
                st.warning(f"Помилка: {step['error']} (агент спробував виправити)")
            elif isinstance(step["result"], dict) and step["result"].get("columns"):
                table = pd.DataFrame(step["result"]["rows"], columns=step["result"]["columns"])
                st.dataframe(table.head(20), hide_index=True, width="stretch")
            elif isinstance(step["result"], list) and step["result"]:
                st.dataframe(pd.DataFrame(step["result"]), hide_index=True, width="stretch")


def ask_example(text: str) -> None:
    # on_click виконується до наступного проходу скрипта, тому натискання не губиться,
    # навіть якщо в новому проході кнопок уже немає
    st.session_state.pending = text


# Нове запитання одразу записуємо в історію. Якщо обробку перервуть (наприклад, ще одним
# натисканням), запитання лишиться без відповіді і буде оброблене в наступному проході.
new_question = st.chat_input("Запитайте про свої витрати…") or st.session_state.pop("pending", None)
limit_reached = False
if new_question:
    if st.session_state.asked >= MAX_QUESTIONS:
        limit_reached = True
    else:
        st.session_state.messages.append({"role": "user", "content": new_question})

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_steps(msg.get("steps", []))

if limit_reached:
    st.info(f"У демо можна поставити до {MAX_QUESTIONS} запитань за сесію. Оновіть сторінку, щоб почати знову.")
    st.stop()

if not st.session_state.messages:
    st.markdown("**Спробуйте запитати:**")
    examples = REAL_EXAMPLES if active == "mine" else DEMO_EXAMPLES
    cols = st.columns(2)
    for i, example in enumerate(examples):
        cols[i % 2].button(
            example, key=f"ex_{active}_{i}", width="stretch", on_click=ask_example, args=(example,)
        )

messages = st.session_state.messages
if messages and messages[-1]["role"] == "user":
    question = messages[-1]["content"]
    # Історія лише з текстів, без проміжних кроків, щоб економити токени
    history = [{"role": m["role"], "content": m["content"]} for m in messages[:-1][-6:]]
    with st.chat_message("assistant"):
        with st.spinner("Агент рахує…"):
            try:
                answer = agent.ask(question, history=history)
                text = answer.text or "Модель не дала відповіді. Спробуйте ще раз."
                steps = [vars(s) for s in answer.steps]
            except RateLimitError:
                text, steps = "Вичерпано безкоштовний ліміт запитів до моделі. Спробуйте за хвилину.", []
            except APIError as exc:
                text, steps = f"Модель тимчасово недоступна: {exc.message}", []
        st.markdown(text)
        render_steps(steps)

    st.session_state.asked += 1
    st.session_state.messages.append({"role": "assistant", "content": text, "steps": steps})
