"""Tests für SONARIS Flipper-Wissensdatenbank, BM25-Retrieval, Systemprompt, MCP & Web-API."""
from __future__ import annotations

import json
from fastapi.testclient import TestClient

from flipper_studio import agent_chat, knowledge, mcp_server, vibecoder
from flipper_studio.web_ui import app


def test_knowledge_index_and_documents():
    st = knowledge.stats()
    assert st["doc_count"] == 12
    assert st["chunk_count"] >= 50
    assert st["index_exists"] is True
    assert st["firmware_ref"] == "1.5.1"
    assert st["sdk_api_ref"] == "88.6"

    docs = knowledge.list_documents()
    assert len(docs) == 12
    for d in docs:
        assert d["sources"], f"Quellen fehlen in {d['file']}"
        assert d["stand"], f"Stand fehlt in {d['file']}"
        full = knowledge.get_document(d["id"])
        assert full and len(full["content"]) > 500


def test_bm25_retrieval_domains():
    cases = [
        ("CC1101 868 MHz EU region", "08_funk_subghz.md"),
        ("application.fam fap_icon stack_size ufbt", "03_fap_entwicklung_sdk_ufbt.md"),
        ("NECext Blaupunkt IR infrared_send", "07_funk_infrarot.md"),
        ("ST25R3916 MIFARE NTAG ISO14443", "09_funk_nfc_rfid_ibutton.md"),
        ("Web Serial 230400 companion dashboard", "11_fullstack_companion_mcp.md"),
        ("BNetzA SRD StGB 202a Recht", "12_recht_sicherheit_grenzen_de_eu.md"),
        ("STM32WB55RG BQ25896 ST7567 Pinout", "01_hardware_architektur.md"),
    ]
    for query, expected_file in cases:
        hits = knowledge.search(query, top_k=3)
        assert hits, f"Keine Treffer für {query}"
        assert hits[0]["file"] == expected_file, f"{query}: erwartet {expected_file}, bekam {hits[0]['file']}"


def test_system_prompt_loaded_in_vibecoder():
    sp = knowledge.load_system_prompt()
    assert "SONARIS ENGINE" in sp
    assert "Plan → Code → Build" in sp
    assert "88.6" in sp
    assert "furi_hal_region_is_frequency_allowed" in sp
    assert vibecoder.get_system_prompt() == sp
    assert vibecoder.SYSTEM_PROMPT == sp


def test_vibecoder_injects_knowledge_and_system_prompt():
    captured: dict = {}

    def fake_chat(messages, system_prompt, provider):
        captured["messages"] = messages
        captured["system_prompt"] = system_prompt
        captured["provider"] = provider
        payload = {
            "appid": "kb_ir_demo",
            "summary": "Minimale IR-Demo mit NECext.",
            "files": {
                "application.fam": 'App(appid="kb_ir_demo", name="KB IR Demo", apptype=FlipperAppType.EXTERNAL, entry_point="kb_ir_demo_app", requires=["gui"], stack_size=2*1024)',
                "main.c": "#include <furi.h>\n#include <gui/gui.h>\nint32_t kb_ir_demo_app(void* p) { UNUSED(p); return 0; }\n",
                "README.md": "# KB IR Demo\n",
            },
        }
        return {"text": json.dumps(payload)}

    res = vibecoder.vibecode(
        "Baue eine kleine NECext Infrarot-Fernbedienung für Blaupunkt TV",
        provider="huggingface",
        preview=False,
        chat_fn=fake_chat,
    )
    assert res["ok"] is True
    assert res["knowledge_hits"]
    assert "SONARIS ENGINE" in captured["system_prompt"]
    user_msg = captured["messages"][-1]["content"]
    assert "SONARIS FLIPPER-WISSENSDATENBANK" in user_msg
    assert "07_funk_infrarot.md" in user_msg


def test_mcp_tool_knowledge_search():
    names = {t["name"] for t in mcp_server.TOOLS}
    assert "flipper_knowledge_search" in names
    res = mcp_server.call_tool("flipper_knowledge_search", {"query": "FuriMessageQueue ViewDispatcher", "top_k": 3})
    assert not res.get("isError")
    sc = res.get("structuredContent") or {}
    assert sc.get("ok") is True
    assert sc.get("count", 0) >= 1
    assert any(h["file"] in ("02_firmware_furi_os.md", "04_gui_canvas_scenes_services.md") for h in sc["results"])


def test_agent_chat_routes_knowledge_locally():
    res = agent_chat.chat("Erkläre CC1101 868 MHz EU Frequenz", session="kb-test", force_local=True)
    assert res["ok"] is True
    assert any(c["tool"] == "flipper_knowledge_search" for c in res["calls"])
    assert "Wissensdatenbank" in res["reply"]


def test_web_api_and_ui_knowledge():
    client = TestClient(app)
    r = client.get("/api/knowledge")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True and len(d["documents"]) == 12

    r2 = client.get("/api/knowledge", params={"q": "ST25R3916 NFC", "top_k": 3})
    assert r2.status_code == 200
    assert len(r2.json()["results"]) >= 1

    r3 = client.get("/api/knowledge/doc", params={"id": "01_hardware_architektur"})
    assert r3.status_code == 200
    assert "STM32WB55RG" in r3.json()["content"]

    r4 = client.get("/api/knowledge/system-prompt")
    assert r4.status_code == 200
    assert "SONARIS ENGINE" in r4.json()["content"]

    home = client.get("/")
    assert home.status_code == 200
    assert 'id="view-knowledge"' in home.text
    assert 'static/knowledge.js' in home.text
