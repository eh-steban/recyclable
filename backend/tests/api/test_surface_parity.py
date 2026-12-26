"""AC-05, AC-43: MCP and the web give the same answer to every gold
question, each surface on its own app and answer cache."""

from collections import Counter

from tests.utils.builders.lookup_world import make_stocked_lookup_world
from tests.utils.surfaces import ask_mcp, ask_web, gold_requests


async def test_mcp_and_web_answer_alike() -> None:
    world = make_stocked_lookup_world()
    requests = gold_requests()

    web = await ask_web(world.look_up, requests)
    mcp = await ask_mcp(world.look_up, requests)

    assert [r.status_code for r in web] == [200] * len(requests)
    assert [is_error for is_error, _ in mcp] == [False] * len(requests)
    assert [content for _, content in mcp] == [r.json() for r in web]
    kinds = Counter(r.json()["kind"] for r in web)
    assert {"answer", "candidates", "not_found", "refusal"} <= set(kinds)
