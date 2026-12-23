import copy

import pytest

from db.models import Platform
from affiliate.planner.prompt import SYSTEM_PROMPT, build_user_prompt
from affiliate.planner.schema import InvalidPlan, format_price, validate_plan
from affiliate.specs import load_brand, load_platforms

SPECS = load_platforms()
BRAND = load_brand()
PLATFORMS = [Platform.youtube, Platform.instagram]

VALID = {
    "platforms": {
        "youtube": {
            "trim": [0.0, 45.0],
            "title": "Gamis Alya, adem buat lebaran",
            "description": "Gamis adem dan nyaman untuk hari raya.",
            "hashtags": ["#gamis", "#ootdhijab", "#lebaran"],
        },
        "instagram": {
            "trim": [0.0, 30.0],
            "caption": "Adem seharian, cocok buat lebaran.",
            "hashtags": ["#gamislebaran", "#ootdhijab", "#busanamuslim"],
        },
    },
    "subtitles": {"style": "brand-default", "highlight": ["adem", "lebaran"]},
    "overlays": [
        {"type": "hook", "text": "Gamis adem buat lebaran?", "start": 0.0, "end": 2.5},
        {"type": "lower_third", "start": 3.0, "end": 7.0},
        {"type": "cta", "start": -3.0},
    ],
    "audio": {"bgm_mood": "ceria", "duck_under_speech": True},
    "look": {"lut": "neutral", "intensity": 0.3},
    "ai_disclosure": {"synthetic_voice": False, "generated_visuals": False},
}


def check(raw, duration=60.0, platforms=PLATFORMS):
    return validate_plan(raw, duration_s=duration, platforms=platforms, specs=SPECS, brand=BRAND)


def mutated(fn):
    raw = copy.deepcopy(VALID)
    fn(raw)
    return raw


def test_valid_plan_passes():
    plan = check(VALID)
    assert plan.platforms.youtube.trim == [0.0, 45.0]


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["platforms"]["youtube"].update(trim=[0.0, 90.0]),
        lambda r: r["platforms"]["instagram"].update(trim=[0.0, 2.0]),
        lambda r: r["platforms"]["instagram"].update(hashtags=["#a"] * 8),
        lambda r: r["platforms"]["youtube"].update(hashtags=["#a"]),
        lambda r: r["platforms"]["youtube"].update(title="Gamis Rp189.000 aja"),
        lambda r: r["platforms"]["instagram"].update(caption="Cuma 189 ribu!"),
        lambda r: r["overlays"][0].update(end=3.5),
        lambda r: r["overlays"][1].update(end=40.0),
        lambda r: r["overlays"][2].update(start=-10.0),
        lambda r: r["overlays"].pop(2),
        lambda r: r["look"].update(intensity=0.8),
        lambda r: r["look"].update(lut="other"),
        lambda r: r["ai_disclosure"].update(synthetic_voice=True),
        lambda r: r["platforms"].pop("instagram"),
        lambda r: r["platforms"].update(shopee={"trim": [0, 30], "caption": "x"}),
        lambda r: r.update(unknown="x"),
    ],
)
def test_invalid_plans_rejected(change):
    with pytest.raises(InvalidPlan):
        check(mutated(change))


def test_instagram_over_max_duration_rejected():
    raw = mutated(lambda r: r["platforms"]["instagram"].update(trim=[0.0, 61.0]))
    with pytest.raises(InvalidPlan, match="instagram length"):
        check(raw, duration=120.0)


def test_invalid_plan_is_permanent_error():
    from affiliate.engine import PermanentError

    with pytest.raises(PermanentError):
        check({})


def test_format_price():
    assert format_price(189000) == "Rp189.000"
    assert format_price(1250000) == "Rp1.250.000"


def test_prompt_contains_schema_limits_and_reviewer_note():
    text = build_user_prompt(
        transcript="halo", duration_s=42.0, product_name="Gamis Alya",
        platforms=PLATFORMS, specs=SPECS, brand=BRAND, reviewer_note="hook kurang kuat",
    )
    assert "Gamis Alya" in text and "hook kurang kuat" in text
    assert '"EditPlan"' in text and "neutral" in text
    assert "189" not in text
    assert "harga" in SYSTEM_PROMPT.lower()


def test_bgm_mood_must_be_a_registered_mood():
    assert check(VALID) is not None
    ok = validate_plan(VALID, duration_s=60.0, platforms=PLATFORMS, specs=SPECS, brand=BRAND, moods=["ceria", "tenang"])
    assert ok.audio.bgm_mood == "ceria"
    with pytest.raises(InvalidPlan, match="bgm_mood"):
        validate_plan(VALID, duration_s=60.0, platforms=PLATFORMS, specs=SPECS, brand=BRAND, moods=["tenang"])


def test_prompt_lists_available_moods_only_when_given():
    kw = dict(transcript="halo", duration_s=42.0, product_name="Gamis Alya",
              platforms=PLATFORMS, specs=SPECS, brand=BRAND)
    assert "salah satu dari: ceria, tenang" in build_user_prompt(**kw, moods=["ceria", "tenang"])
    assert "bgm_mood harus" not in build_user_prompt(**kw)


def test_prompt_without_narration_omits_transcript():
    from affiliate.planner.prompt import build_user_prompt
    from affiliate.specs import load_brand, load_platforms

    kwargs = dict(
        duration_s=20.0, product_name="Gamis", platforms=[Platform.youtube],
        specs=load_platforms(), brand=load_brand(),
    )
    with_speech = build_user_prompt(transcript="lirik lagu", **kwargs)
    without = build_user_prompt(transcript="lirik lagu", has_narration=False, **kwargs)
    assert "lirik lagu" in with_speech
    assert "lirik lagu" not in without and "tidak memiliki narasi" in without


def test_prompt_carries_visual_notes_and_edited_video_rules():
    from affiliate.planner.prompt import SYSTEM_PROMPT, build_user_prompt
    from affiliate.specs import load_brand, load_platforms

    kwargs = dict(
        transcript="", duration_s=12.7, product_name="Refi One Set", platforms=[Platform.tiktok],
        specs=load_platforms(), brand=load_brand(), has_narration=False,
    )
    plain = build_user_prompt(**kwargs)
    text = build_user_prompt(
        **kwargs, visual={"ringkasan": "Model berputar memakai set magenta", "latar": ""},
        product_details=["Refi One Set Rok Plisket Premium"], pre_edited=True,
    )
    assert "Catatan visual" not in plain and "sudah diedit" not in plain
    assert "- ringkasan: Model berputar memakai set magenta" in text and "latar" not in text
    assert "Nama lengkap produk di toko: Refi One Set Rok Plisket Premium" in text
    assert "sudah diedit pemilik" in text
    assert "Baris pertama setiap caption" in SYSTEM_PROMPT and "Hashtag huruf kecil" in SYSTEM_PROMPT
