"""Перевірка точності агента.

Запуск:
  python -m eval.run              # усі запитання, результати в eval/results.md
  python -m eval.run --dry-run    # лише показати правильні відповіді, без виклику моделі
  python -m eval.run --delay 5    # пауза між запитаннями (для безкоштовних лімітів)
"""
from __future__ import annotations

import argparse
import re
import time
from datetime import datetime
from pathlib import Path

from spending_agent.config import db_path
from spending_agent.demo_data import ensure_demo_db

from .cases import CASES, expected_for

RESULTS = Path(__file__).parent / "results.md"
_NUMBER = re.compile(r"\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")


def numbers_in(text: str) -> list[float]:
    """Витягує числа з тексту: '1 240,50 грн' -> 1240.5"""
    found = []
    for raw in _NUMBER.findall(text):
        cleaned = re.sub(r"[   ]", "", raw).replace(",", ".")
        try:
            found.append(float(cleaned))
        except ValueError:
            pass
    return found


def check(kind: str, expected: list, answer: str) -> bool:
    if kind == "number":
        got = numbers_in(answer)
        return all(any(abs(g - e) <= max(1.0, abs(e) * 0.01) for g in got) for e in expected)
    text = answer.lower()
    return all(str(e).lower() in text for e in expected)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--delay", type=float, default=4.0)
    args = parser.parse_args()

    path = db_path("demo")
    ensure_demo_db(path)

    if args.dry_run:
        for i, case in enumerate(CASES, 1):
            print(f"{i:>2}. {case['question']}\n    очікується: {expected_for(case, path)}")
        return

    from spending_agent.agent import SpendingAgent

    agent = SpendingAgent(path)
    rows, passed, total_seconds, errors_in_row = [], 0, 0.0, 0
    for i, case in enumerate(CASES, 1):
        expected = expected_for(case, path)
        try:
            answer = agent.ask(case["question"])
            text, seconds, steps = answer.text, answer.seconds, len(answer.steps)
            errors_in_row = 0
        except Exception as exc:  # одна помилка API не зупиняє всю перевірку
            text, seconds, steps = f"ПОМИЛКА: {exc}", 0.0, 0
            errors_in_row += 1
            if errors_in_row >= 3:
                raise SystemExit(f"Три помилки API поспіль, перевірку зупинено. Остання: {exc}")
        ok = check(case["kind"], expected, text)
        passed += ok
        total_seconds += seconds
        print(f"{'✅' if ok else '❌'} {i:>2}. {case['question']}  ({seconds:.1f} с, кроків: {steps})")
        if not ok:
            print(f"      очікувалось: {expected}\n      відповідь: {text[:200]}")
        rows.append((i, case["question"], ok, expected, text.replace("\n", " "), seconds, steps))
        if i < len(CASES):
            time.sleep(args.delay)

    accuracy = passed / len(CASES) * 100
    print(f"\nТочність: {passed}/{len(CASES)} = {accuracy:.0f}%")

    lines = [
        "# Результати перевірки агента",
        "",
        f"- Дата: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Модель: `{agent.config.provider} / {agent.config.model}`",
        f"- **Точність: {passed}/{len(CASES)} ({accuracy:.0f}%)**",
        f"- Середній час відповіді: {total_seconds / len(CASES):.1f} с",
        "",
        "| # | Запитання | ✓ | Очікувалось | Відповідь агента | Кроків |",
        "|---|---|---|---|---|---|",
    ]
    for i, q, ok, expected, text, _seconds, steps in rows:
        short = text[:160].replace("|", "/")
        lines.append(f"| {i} | {q} | {'✅' if ok else '❌'} | {expected} | {short} | {steps} |")
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Збережено в {RESULTS}")


if __name__ == "__main__":
    main()
