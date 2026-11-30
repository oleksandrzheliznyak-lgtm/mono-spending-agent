"""Тести даних: категорії, підписки, оцінювач відповідей."""
import pytest

from eval.run import check, numbers_in
from spending_agent.categories import categorize
from spending_agent.demo_data import build_demo_db, generate
from spending_agent.subscriptions import find_subscriptions


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("data") / "demo.db"
    build_demo_db(path)
    return path


def test_demo_data_is_deterministic():
    assert generate() == generate()


def test_categorize_prefers_merchant_rules():
    assert categorize("Glovo", 5812, -300) == "Доставка їжі"   # MCC каже «ресторан»
    assert categorize("Пузата Хата", 5812, -300) == "Кафе та ресторани"
    assert categorize("Невідомо", 9999, -10) == "Інше"
    assert categorize("Переказ від друга", 4829, 500) == "Надходження"


def test_subscriptions_found(demo_db):
    names = {s["name"] for s in find_subscriptions(demo_db)}
    assert {"Netflix", "Spotify", "Apple iCloud", "YouTube Premium", "Sport Life", "Київстар"} <= names
    # щоденне метро й кава повторюються, але це не підписки
    assert "Київ Цифровий" not in names


def test_numbers_in_handles_ukrainian_format():
    assert numbers_in("Ви витратили 1 240,50 грн, це на 12% більше") == [1240.5, 12.0]


def test_check_number_tolerance():
    assert check("number", [1240.5], "Приблизно 1 241 грн")
    assert not check("number", [1240.5], "Близько 1 300 грн")
    assert check("contains", ["netflix"], "Ваші підписки: Netflix, Spotify")
