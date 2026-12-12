from agent.prompts import load_system_prompt


def test_schema_goes_into_prompt():
    text = load_system_prompt("orders(order_id INTEGER, status STRING)")
    assert "orders(order_id INTEGER, status STRING)" in text
    assert "{schema}" not in text and "{dataset}" not in text


def test_prompt_without_schema():
    assert "(use get_schema)" in load_system_prompt()
