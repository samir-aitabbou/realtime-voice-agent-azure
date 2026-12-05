import json

from voicelive_app.agent_metadata import METADATA_KEY, chunk_config, unchunk_config


def test_small_config_single_entry():
    meta = chunk_config({"session": {"voice": {"name": "en-US-Ava"}}})
    assert list(meta) == [METADATA_KEY]


def test_large_config_is_split_under_512_chars_and_round_trips():
    config = {"session": {"instructions": "x" * 1300, "voice": {"name": "en-US-Ava:DragonHDLatestNeural"}}}
    meta = chunk_config(config)
    assert len(meta) == 3
    assert list(meta)[1:] == [f"{METADATA_KEY}.1", f"{METADATA_KEY}.2"]
    assert all(len(v) <= 512 for v in meta.values())
    assert unchunk_config(meta) == config


def test_agent_yaml_config_round_trips():
    import yaml

    from voicelive_app.config import PROJECT_ROOT

    spec = yaml.safe_load((PROJECT_ROOT / "agent" / "voice-agent.yaml").read_text())
    meta = chunk_config(spec["voice_live"])
    assert unchunk_config(meta) == spec["voice_live"]
    assert json.loads("".join(meta.values()))["session"]["turn_detection"]["type"] == "azure_semantic_vad"


def test_missing_metadata():
    assert unchunk_config(None) is None
    assert unchunk_config({"other": "1"}) is None
