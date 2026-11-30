"""Вебчат: запуск командою `streamlit run app.py`."""
from __future__ import annotations

import pandas as pd
import streamlit as st
from openai import APIError, RateLimitError

from spending_agent.agent import SpendingAgent
from spending_agent.config import ConfigError, data_mode, db_path, setting
from spending_agent.demo_data import ensure_demo_db

st.set_page_config(page_title="Mono Spending Agent", page_icon="💳", layout="centered")

MAX_QUESTIONS = int(setting("MAX_QUESTIONS_PER_SESSION", "15") or 15)
EXAMPLES = [
    "Скільки я витратив у листопаді і як це порівняно з жовтнем?",
    "Які в мене регулярні підписки і скільки вони коштують на рік?",
    "Що було незвичного в моїх витратах?",
    "На що я витрачаю найбільше на вихідних?",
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


mode = data_mode()
st.title("💳 Mono Spending Agent")
if mode == "demo":
    st.caption(
        "ШІ-агент відповідає на запитання про витрати за банківською випискою. "
        "**Це демо на вигаданих даних** (червень–листопад 2026): справжні транзакції "
        "сюди не завантажуються. Під кожною відповіддю видно SQL, який виконав агент."
    )
else:
    st.caption("Режим ваших даних з monobank. Працює лише локально.")

try:
    agent = load_agent(mode)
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


for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_steps(msg.get("steps", []))

if not st.session_state.messages:
    st.markdown("**Спробуйте запитати:**")
    cols = st.columns(2)
    for i, example in enumerate(EXAMPLES):
        if cols[i % 2].button(example, key=f"ex{i}", width="stretch"):
            st.session_state.pending = example
            st.rerun()

question = st.chat_input("Запитайте про свої витрати…") or st.session_state.pop("pending", None)

if question:
    if st.session_state.asked >= MAX_QUESTIONS:
        st.info(f"У демо можна поставити до {MAX_QUESTIONS} запитань за сесію. Оновіть сторінку, щоб почати знову.")
        st.stop()

    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    # Історія лише з текстів, без проміжних кроків, щоб економити токени
    history = [
        {"role": m["role"], "content": m["content"]} for m in st.session_state.messages[:-1][-6:]
    ]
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
