from newsboard.normalize import (
    ModelMatcher,
    doc_id_for,
    norm_name,
    price_per_token_to_mtok,
    slug_for,
    strip_effort_suffix,
)


def test_price_conversion_is_exact():
    # OpenRouter reports USD per single token as strings.
    assert price_per_token_to_mtok("0.000003") == 3.0
    assert price_per_token_to_mtok("0.0000025") == 2.5
    assert price_per_token_to_mtok("0") == 0.0
    assert price_per_token_to_mtok(None) is None
    assert price_per_token_to_mtok("") is None


def test_doc_id_roundtrip():
    assert doc_id_for("anthropic/claude-sonnet-5") == "anthropic__claude-sonnet-5"
    assert slug_for("anthropic__claude-sonnet-5") == "anthropic/claude-sonnet-5"


def test_norm_name_unifies_source_spellings():
    # OpenRouter slug tail, Epoch version, LMArena display name — one key.
    assert norm_name("claude-opus-4.7") == "claude-opus-4-7"
    assert norm_name("claude-opus-4-7") == "claude-opus-4-7"
    assert norm_name("Claude Opus 4.7") == "claude-opus-4-7"
    assert norm_name("Gemini 3.1 Pro Preview (thinking high)") == "gemini-3-1-pro-preview"


def test_strip_effort_suffix():
    assert strip_effort_suffix("glm-5.2_max") == "glm-5.2"
    assert strip_effort_suffix("claude-opus-4-7_unknown") == "claude-opus-4-7"
    # Not an effort token -> untouched.
    assert strip_effort_suffix("qwen_2.5") == "qwen_2.5"
    assert strip_effort_suffix("gemini-3.1-pro-preview") == "gemini-3.1-pro-preview"


def test_matcher_exact_and_variants():
    m = ModelMatcher()
    m.add("anthropic/claude-sonnet-5", ["anthropic/claude-sonnet-5", "claude-sonnet-5", "Claude Sonnet 5"])
    m.add("openai/gpt-5.5", ["openai/gpt-5.5", "gpt-5.5", "GPT-5.5"])

    assert m.match("Claude Sonnet 5") == "anthropic/claude-sonnet-5"
    # Date-versioned and effort-suffixed leaderboard names resolve too.
    assert m.match("claude-sonnet-5-20260114") == "anthropic/claude-sonnet-5"
    assert m.match("gpt-5.5_high") == "openai/gpt-5.5"
    assert m.match("GPT-5.5 (thinking)") == "openai/gpt-5.5"


def test_matcher_does_not_cross_versions():
    m = ModelMatcher()
    m.add("openai/gpt-5", ["gpt-5"])
    m.add("openai/gpt-5.5", ["gpt-5.5"])
    assert m.match("gpt-5.5") == "openai/gpt-5.5"
    assert m.match("gpt-5") == "openai/gpt-5"
    assert m.match("some-unrelated-model") is None


def test_marketing_suffix_recovers_flavor_names():
    m = ModelMatcher()
    m.add("google/gemini-3.1-pro-preview", ["gemini-3.1-pro-preview"])
    m.add("moonshotai/kimi-k2", ["kimi-k2"])
    m.add_stripped("google/gemini-3.1-pro-preview", ["gemini-3.1-pro-preview"])
    # Epoch says "Gemini 3.1 Pro"; OpenRouter only lists the -preview slug.
    assert m.match("Gemini 3.1 Pro") == "google/gemini-3.1-pro-preview"
    # Query-side strip: "Kimi-K2-Instruct" is the kimi-k2 weights.
    assert m.match("Kimi-K2-Instruct") == "moonshotai/kimi-k2"


def test_marketing_suffix_refuses_false_joins():
    m = ModelMatcher()
    m.add("openai/o1", ["o1"])
    m.add("qwen/qwen3-14b", ["qwen3-14b"])
    # o1-preview was a DIFFERENT model: min-length guard blocks the strip.
    assert m.match("o1-preview") is None
    # Stripped keys never reach fuzzy: qwen(1)-14b-chat != qwen3-14b.
    assert m.match("qwen-14b-chat") is None


def test_match_tiers_rank_confidence():
    m = ModelMatcher()
    m.add("openai/o1", ["o1"])
    assert m.match_tiered("o1") == ("openai/o1", "exact")
    assert m.match_tiered("o1_high") == ("openai/o1", "variant")
    assert m.match_tiered("never-heard-of-it") == (None, None)


def test_matcher_indexes_slug_alias_tails():
    m = ModelMatcher()
    # A date-versioned canonical_slug alias also answers by its tail.
    m.add("moonshotai/kimi-k2", ["moonshotai/kimi-k2-0711"])
    assert m.match("kimi-k2-0711") == "moonshotai/kimi-k2"
