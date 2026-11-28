# VERSION: v1.2.0 — 2026-11-28 — 다른 계정 조회수(view_count) 수집·분석, 경쟁 계정 전용 분석 테스트
"""
다른(경쟁) 계정 분석 검증.

- 수집: view_count 요청 → views 매핑, 거부 시 필드 단계적 대체(이후 계정에도 학습 적용),
  인스타그램 로그인 토큰/미지원 응답은 즉시 명확한 오류.
- 분석: 데모(정답이 심어진) 경쟁 계정의 조회수에서 포맷 효과를 올바른 방향으로 찾는지,
  조회수가 일부/전부 없을 때 참여 지표로만 안전하게 내려가는지, 기준선이 과거 정보만 쓰는지.
- 내 게시물이 0개여도 analyze-competitors로 리포트가 만들어지는지.
"""
import json

import numpy as np
import pandas as pd
import pytest

from insta_analyzer.cli import main
from insta_analyzer.config import ApiConfig, Config
from insta_analyzer.features import add_engagement_index, build_features
from insta_analyzer.pipeline import analyze_competitor_dir, run_competitor_pipeline
from insta_analyzer.schema import ensure_schema, read_posts_csv, write_posts_csv
from insta_analyzer.sources.demo import generate_demo
from insta_analyzer.sources.graph_api import (INSTAGRAM_HOST, BusinessDiscoveryUnavailable, GraphClient,
                                              fetch_competitors)
from insta_analyzer.validate import validate_posts
from tests.conftest import AS_OF
from tests.test_graph_api import TOKEN, FakeResp, FakeSession


def _client(handler, **kw):
    session = FakeSession(handler)
    return GraphClient(TOKEN, ApiConfig(min_interval_sec=0.0, **kw), session=session, sleep=lambda s: None), session


def _bd_payload(name, media):
    return {"business_discovery": {"username": name, "followers_count": 5000, "media_count": len(media),
                                   "media": {"data": media}}}


def _media(i, fmt="REELS", views=1000):
    m = {"id": f"x{i}", "caption": f"게시물 {i}", "media_type": "VIDEO" if fmt == "REELS" else "IMAGE",
         "media_product_type": fmt, "timestamp": "2026-09-01T00:00:00+0000", "like_count": 100, "comments_count": 5}
    if views is not None:
        m["view_count"] = views
    return m


# ------------------------------------------------------------------------------------- 수집
def test_business_discovery_requests_view_count_and_maps_views():
    def handler(url, params):
        assert "view_count" in params["fields"]
        return FakeResp(200, _bd_payload("rival", [_media(1, views=12345), _media(2, "FEED", views=None)]))

    client, _ = _client(handler)
    posts, accounts = fetch_competitors(client, "42", ["@rival"])
    p = posts.set_index("post_id")
    assert p.loc["x1", "views"] == 12345 and np.isnan(p.loc["x2", "views"])
    assert p.loc["x1", "likes"] == 100 and p.loc["x1", "format"] == "reel"
    assert accounts[0]["media_fields"] == "with_views" and accounts[0]["views_coverage"] == 0.5


def test_view_count_rejected_falls_back_and_is_learned_for_next_accounts():
    def handler(url, params):
        if "view_count" in params["fields"]:
            return FakeResp(400, {"error": {"code": 100, "message": "Tried accessing nonexisting field (view_count)"}})
        name = "a" if "username(a)" in params["fields"] else "b"
        return FakeResp(200, _bd_payload(name, [_media(1, views=None)]))

    client, session = _client(handler)
    posts, accounts = fetch_competitors(client, "42", ["a", "b"])
    assert [a["media_fields"] for a in accounts] == ["no_views", "no_views"]
    assert posts["views"].isna().all() and len(posts) == 2
    # 계정 a: 실패 1회 + 재요청 1회, 계정 b: 학습된 필드로 바로 1회 → 총 3회
    assert len(session.calls) == 3 and "view_count" not in session.calls[2][1]["fields"]


def test_instagram_login_token_raises_before_any_call():
    client, session = _client(lambda url, params: FakeResp(200, {}), host=INSTAGRAM_HOST)
    with pytest.raises(BusinessDiscoveryUnavailable, match="페이스북 로그인"):
        fetch_competitors(client, "me", ["rival"])
    assert session.calls == []


def test_business_discovery_field_missing_raises_without_field_fallback():
    def handler(url, params):
        return FakeResp(400, {"error": {"code": 100, "message": "Tried accessing nonexisting field (business_discovery)"}})

    client, session = _client(handler)
    with pytest.raises(BusinessDiscoveryUnavailable):
        fetch_competitors(client, "42", ["rival", "other"])
    assert len(session.calls) == 1  # 필드를 줄여 재시도하지 않는다(토큰/호스트 문제)


def test_failed_account_is_skipped_others_collected():
    def handler(url, params):
        if "username(personal)" in params["fields"]:
            return FakeResp(400, {"error": {"code": 110, "message": "Invalid user id"}})
        return FakeResp(200, _bd_payload("rival", [_media(1)]))

    client, _ = _client(handler)
    posts, accounts = fetch_competitors(client, "42", ["personal", "rival"])
    assert [a["username"] for a in accounts] == ["rival"] and len(posts) == 1


# ------------------------------------------------------------------------------------- 분석
@pytest.fixture(scope="module")
def demo_comp(tmp_path_factory):
    base = tmp_path_factory.mktemp("comp")
    generate_demo(base / "data", seed=42, as_of=AS_OF)
    cdir = base / "data" / "competitors"
    return base, read_posts_csv(cdir / "posts.csv"), json.loads((cdir / "accounts.json").read_text(encoding="utf-8"))


def _tests_for(comp, objective):
    t = comp["tests"]
    return t[t["objective"] == objective].set_index(["factor", "level"])


def test_competitor_views_recover_planted_format_effects(demo_comp):
    _, posts, accounts = demo_comp
    comp, rep, _ = analyze_competitor_dir(posts, accounts, Config(), AS_OF)
    assert comp["objectives"] == ["views", "engagement"] and comp["primary"] == "views"
    v = _tests_for(comp, "views")
    assert v.loc[("format", "reel"), "lift"] > 1.3 and v.loc[("format", "reel"), "evidence"] == "strong"
    assert v.loc[("format", "photo"), "lift"] < 0.85 and v.loc[("format", "photo"), "evidence"] == "strong"
    assert v.loc[("hashtag_bin", "16개+"), "lift"] < 1.0  # 심어둔 효과 -0.35(log2)
    acc = comp["accounts"].set_index("account")
    assert (acc["views_coverage"] == 1.0).all() and acc["median_views"].notna().all()
    assert comp["summary"]["views_posts"] == comp["summary"]["engagement_posts"] == comp["n_posts"]


def test_partial_views_coverage_excludes_only_from_views_objective(demo_comp):
    _, posts, accounts = demo_comp
    p = posts.copy()
    p.loc[p["format"] == "photo", "views"] = np.nan  # 사진은 view_count가 안 온다고 가정
    comp, rep, _ = analyze_competitor_dir(p, accounts, Config(), AS_OF)
    v, e = _tests_for(comp, "views"), _tests_for(comp, "engagement")
    assert ("format", "photo") not in v.index and ("format", "reel") in v.index
    assert ("format", "photo") in e.index
    assert comp["views_coverage_by_format"]["photo"] == 0.0
    assert "competitor_partial_views" in {i.code for i in rep.issues}


def test_no_views_at_all_falls_back_to_engagement_only(demo_comp):
    _, posts, accounts = demo_comp
    p = posts.assign(views=np.nan)
    comp, rep, _ = analyze_competitor_dir(p, accounts, Config(), AS_OF)
    assert comp["objectives"] == ["engagement"] and comp["exposure_source"] == "engagement_proxy"
    assert "competitor_no_views" in {i.code for i in rep.issues}
    assert comp["top_posts"]["view_index"].isna().all()


def test_engagement_index_uses_only_past(cfg):
    from tests.conftest import make_posts
    posts = make_posts(40)
    f1 = add_engagement_index(build_features(posts, cfg, AS_OF), cfg)
    altered = posts.copy()
    altered.loc[30:, "likes"] = altered.loc[30:, "likes"] * 100  # 미래만 조작
    f2 = add_engagement_index(build_features(altered, cfg, AS_OF), cfg)
    pd.testing.assert_series_equal(f1.loc[:30, "eng_baseline"], f2.loc[:30, "eng_baseline"])
    pd.testing.assert_series_equal(f1.loc[:29, "log2_eng"], f2.loc[:29, "log2_eng"])


def test_forced_exposure_source_is_validated(cfg):
    from tests.conftest import make_posts
    with pytest.raises(ValueError):
        build_features(make_posts(5), cfg, AS_OF, exposure_source="impressions")


def test_competitor_analysis_is_deterministic(demo_comp):
    _, posts, accounts = demo_comp
    c1, _, _ = analyze_competitor_dir(posts, accounts, Config(), AS_OF)
    c2, _, _ = analyze_competitor_dir(posts, accounts, Config(), AS_OF)
    pd.testing.assert_frame_equal(c1["tests"], c2["tests"])


def test_views_below_likes_flagged(cfg):
    from tests.conftest import make_posts
    p = make_posts(10)
    p.loc[3, "views"] = 1.0
    _, rep = validate_posts(p, cfg, AS_OF)
    assert "views_below_likes" in {i.code for i in rep.issues}


# --------------------------------------------------------------------- 내 게시물 0개 + 다른 계정만
@pytest.fixture
def empty_own_with_competitors(demo_comp, tmp_path):
    base, posts, accounts = demo_comp
    d = tmp_path / "me"
    (d / "competitors").mkdir(parents=True)
    write_posts_csv(ensure_schema(pd.DataFrame()), d / "posts.csv")  # 내 계정: 게시물 0개
    (d / "account.json").write_text(json.dumps({"username": "empty_me", "fetched_at": AS_OF.isoformat()}),
                                    encoding="utf-8")
    write_posts_csv(posts, d / "competitors" / "posts.csv")
    (d / "competitors" / "accounts.json").write_text(json.dumps(accounts, ensure_ascii=False), encoding="utf-8")
    return d


def test_competitor_only_pipeline_writes_reports(empty_own_with_competitors, tmp_path):
    co = run_competitor_pipeline(empty_own_with_competitors, tmp_path / "out", Config())
    html = (tmp_path / "out" / "report.html").read_text(encoding="utf-8")
    for needle in ("다른 계정 조회수·참여 분석", "다른 계정에서 조회수를 올린 요인", "유료(광고)+오가닉", "prefers-color-scheme"):
        assert needle in html
    assert ">nan<" not in html.lower() and "×nan" not in html.lower()
    assert "{:.2f}" not in html and "≤{" not in html and "{w}" not in html  # 포맷 문자열 누락 방지
    doc = json.loads((tmp_path / "out" / "competitors.json").read_text(encoding="utf-8"))
    assert doc["mode"] == "competitors_only" and doc["objectives"] == ["views", "engagement"]
    assert (tmp_path / "out" / "tables" / "competitor_tests.csv").exists()
    md = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "## 포맷별 성과" in md and "nan" not in md.lower()
    assert co.as_of == AS_OF


def test_cli_analyze_competitors_and_hint_from_analyze(empty_own_with_competitors, tmp_path, capsys):
    d = str(empty_own_with_competitors)
    rc = main(["--log-level", "WARNING", "analyze-competitors", "--data", d, "--out", str(tmp_path / "o")])
    out = capsys.readouterr().out
    assert rc == 0 and "다른 계정 3개" in out and "[조회수]" in out and "@rival_home_cook" in out
    rc = main(["--log-level", "WARNING", "analyze", "--data", d, "--out", str(tmp_path / "o2")])
    assert rc == 1 and "analyze-competitors" in capsys.readouterr().err


def test_cli_analyze_competitors_without_data_fails_cleanly(tmp_path, capsys):
    rc = main(["--log-level", "WARNING", "analyze-competitors", "--data", str(tmp_path / "none")])
    assert rc == 1 and "benchmark" in capsys.readouterr().err


def test_cli_benchmark_keeps_existing_data_when_nothing_collected(monkeypatch, tmp_path, capsys):
    import insta_analyzer.sources.graph_api as ga

    cdir = tmp_path / "competitors"
    cdir.mkdir()
    (cdir / "posts.csv").write_text("keep-me", encoding="utf-8")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "EAAB-TEST-TOKEN-123456")
    monkeypatch.setattr(ga, "connect", lambda *a, **k: (None, "42"))
    monkeypatch.setattr(ga, "fetch_competitors", lambda *a, **k: (ensure_schema(pd.DataFrame()), []))
    rc = main(["--log-level", "WARNING", "benchmark", "--data", str(tmp_path), "--usernames", "nobody"])
    assert rc == 1 and (cdir / "posts.csv").read_text(encoding="utf-8") == "keep-me"
    assert "기존 데이터는 바꾸지 않았습니다" in capsys.readouterr().err


def test_main_report_competitor_section_shows_views(tmp_path):
    """내 계정 리포트의 경쟁 계정 섹션도 조회수 기준 결과를 보여준다(v1.1.2는 참여 기준만)."""
    from insta_analyzer.pipeline import run_pipeline
    from insta_analyzer.sources.demo import TOPIC_KEYWORDS
    generate_demo(tmp_path / "data", seed=7, n_posts=120, as_of=AS_OF)
    cfg = Config()
    cfg.topics = dict(TOPIC_KEYWORDS)
    po = run_pipeline(tmp_path / "data", tmp_path / "out", cfg)
    assert po.result.competitors["objectives"] == ["views", "engagement"]
    html = (tmp_path / "out" / "report.html").read_text(encoding="utf-8")
    assert "경쟁 계정 벤치마크" in html and "다른 계정에서 조회수를 올린 요인" in html
