"""Claude 호출: 보도자료 1차 평가(score) + HOT & NEW 캐러셀 문구 작성(draft)."""
import base64
import json
from pathlib import Path

import anthropic
import yaml

client = anthropic.Anthropic()          # ANTHROPIC_API_KEY 환경변수 사용
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Refused(Exception):
    pass


def _call(model, system, content, schema, effort="medium", max_tokens=16000):
    resp = client.beta.messages.create(
        model=model,
        max_tokens=max_tokens,
        betas=[FALLBACK_BETA],
        fallbacks="default",            # 안전 분류기가 거절하면 다른 모델로 자동 재시도
        output_config={"effort": effort,
                       "format": {"type": "json_schema", "schema": schema}},
        system=system,
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason == "refusal":
        raise Refused(str(resp.stop_details))
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("응답이 max_tokens 에서 잘렸습니다")
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)


# ── 1. AI 1차 평가 (시의성, 저장/공유) ───────────────────────────────
def _score_schema(axes):
    axis_obj = {
        "type": "object",
        "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["score", "reason"], "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "is_culture_news": {"type": "boolean"},
            "kind": {"type": "string", "enum": ["영화", "시리즈", "전시", "공연", "행사", "기타"]},
            "title": {"type": "string"},
            "publisher": {"type": "string"},
            "is_partner": {"type": "boolean"},
            "key_date": {"type": "string"},
            "key_date_type": {"type": "string", "enum": ["개봉", "재개봉", "공개", "오픈", "종료", "행사", "없음"]},
            "end_date": {"type": "string"},
            "venue": {"type": "string"},
            "summary": {"type": "string"},
            "scores": {
                "type": "object",
                "properties": {a["key"]: axis_obj for a in axes.values()},
                "required": [a["key"] for a in axes.values()],
                "additionalProperties": False,
            },
        },
        "required": ["is_culture_news", "kind", "title", "publisher", "is_partner", "key_date",
                     "key_date_type", "end_date", "venue", "summary", "scores"],
        "additionalProperties": False,
    }


def score(model, scoring, today, mail, n_images, holds):
    axes = scoring["axes"]
    rubric = yaml.safe_dump({"axes": axes, "partners": scoring.get("partners", [])},
                            allow_unicode=True, sort_keys=False)
    held = "\n".join(f"- {h['title']}: {h['reason']}" for h in holds[-15:]) or "(아직 없음)"
    system = f"""당신은 LIFEPLUS TV 인스타그램 'HOT & NEW' 콘텐츠의 1차 평가 담당입니다.
HOT & NEW 는 라플 공식 메일로 받은 보도자료(영화 개봉, 전시, 공연 소식)를 캐러셀로 만드는 콘텐츠입니다.
보도자료는 홍보 자료이므로 전문성은 평가하지 않습니다. 아래 두 축만 0~10점으로 매깁니다.

규칙
- 오늘 날짜는 {today} 입니다. 시의성은 오늘부터 key_date(개봉·오픈) 또는 end_date(종료)까지 남은 날로 판단합니다.
- 축마다 reason 은 근거가 드러나는 한국어 한 문장(40자 안팎). 예: "12/10 개봉, D-8", "전국 개봉, 연말 극장 리스트로 묶기 좋음".
- 메일에 없는 사실은 지어내지 않습니다. 모르면 낮게 주고 reason 에 '정보 없음'.
- publisher: 이 보도자료를 낸 곳(수입·배급사, 미술관, 홍보대행사 중 작품의 제공처). 발행처 연속 규칙에 씁니다.
- 보도자료가 아닌 메일(광고, 구독 안내, 업무 메일 등)은 is_culture_news=false.
- 날짜는 YYYY-MM-DD, 없으면 빈 문자열.
- is_partner: 배급·주최가 partners 목록에 해당하면 true.

기준표
{rubric}

최근 사람이 보류한 사례 (비슷한 소재는 보수적으로)
{held}"""
    content = (f"제목: {mail['subject']}\n보낸 사람: {mail['sender']}\n받은 시각: {mail['received_at']}\n"
               f"첨부 이미지: {n_images}장\n\n본문:\n{mail['text']}")
    return _call(model, system, content, _score_schema(axes), effort="medium", max_tokens=8000)


# ── 2. HOT & NEW 캐러셀 문구 (lifeplus-insta-carousel 스킬 기준) ─────────
DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "badge": {"type": "string"},
        "cover_title": {"type": "string"},
        "work_title": {"type": "string"},
        "credit": {"type": "string"},
        "cover_image": {"type": "integer"},
        "cover_focus": {"type": "array", "items": {"type": "number"}},
        "info": {"type": "array", "items": {
            "type": "object",
            "properties": {"label": {"type": "string"}, "value": {"type": "string"}},
            "required": ["label", "value"], "additionalProperties": False}},
        "pages": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "heading": {"type": "string"}, "body": {"type": "string"},
                "image": {"type": "integer"},
                "focus": {"type": "array", "items": {"type": "number"}},
                "dark": {"type": "boolean"},
            },
            "required": ["heading", "body", "image", "focus", "dark"], "additionalProperties": False}},
        "info_page": {"type": "object", "properties": {
            "heading": {"type": "string"},
            "rows": {"type": "array", "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "value": {"type": "string"}},
                "required": ["label", "value"], "additionalProperties": False}},
            "image": {"type": "integer"},
            "focus": {"type": "array", "items": {"type": "number"}},
        }, "required": ["heading", "rows", "image", "focus"], "additionalProperties": False},
        "caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "outside_facts": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["badge", "cover_title", "work_title", "credit", "cover_image", "cover_focus",
                 "info", "pages", "info_page", "caption", "hashtags", "outside_facts"],
    "additionalProperties": False,
}

STYLE_EXAMPLE = json.dumps({
    "badge": "11월 25일 디즈니+ 공개",
    "cover_title": "마녀의 딸들은 어떻게 자유로워지는가",
    "work_title": "헥스: 마녀왕국",
    "pages": [
        {"heading": "성장과 모험의 주체가 된 엄마와 딸",
         "body": "열여섯 살 소녀 빌리는 자신에게 마법의 힘이 깃들어 있다는 사실을 발견합니다. 마녀들이 살아가는 세계 ‘헥스’에 발을 들인 빌리는 자신의 능력을 탐색하고, 엄마가 오랫동안 감춰온 가족의 비밀과 마주하는데요."},
        {"heading": "능력의 증명이 아닌, 능력의 은폐",
         "body": "마녀는 특별한 능력을 가진 존재이기에 앞서, 사회가 허용한 여성의 경계 바깥으로 밀려난 존재입니다. 그렇기에 빌리의 성장은 새로운 능력을 획득하는 과정이 아니라, 이미 주어진 가능성을 금지해온 질서를 의심하는 데서 출발합니다."},
    ],
}, ensure_ascii=False, indent=1)


def _image_block(path):
    data = base64.standard_b64encode(Path(path).read_bytes()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def draft(model, mail, item, images, feedback=None):
    system = f"""당신은 LIFEPLUS TV 인스타그램 'HOT & NEW' 캐러셀(1080×1350, 6~8장)을 쓰는 문화 에디터입니다.
구성: 커버 1장 + 내지 4~6장(pages) + 마지막 정보 장(info_page) 1장.

장별 규칙과 글자 수 (넘치면 카드 밖으로 잘립니다)
- badge: 커버 좌상단 배지. 지금 볼 수 있는 방법을 짧게. 예 "12월 10일 극장 개봉", "지금 극장에서 상영 중", "지금 전시 중", "12월 2일 CGV 단독 재개봉". 14자 이내.
- cover_title: 질문형이거나 궁금증을 만드는 훅 한 문장, 공백 포함 18자 이내(2줄, 한 줄 9자 안팎). 작품명을 그대로 쓰지 말 것.
- work_title: 작품 공식 한글 제목(꺾쇠 없이).
- pages[0]: 첫 내지. 줄거리·소개. 이미지 우상단에 info(정보 박스)가 함께 들어갑니다.
- pages[1:]: 한 장에 한 관점(감독·작가, 수상 이력, 배우, 연출·볼거리, 이번 상영·전시만의 포인트 등). heading 은 그 장의 핵심 문장.
- heading: 20자 이내. body: 공백 포함 100~120자.
- dark: 사진이 어둡거나 인물 클로즈업이고 감정·해석이 중심인 장만 true. 전체 중 1~2장만.
- info: 첫 내지 정보 박스. 영화면 개봉일(또는 공개일)/감독/주연, 전시·공연이면 기간/장소/작가(출연). 값은 짧게, 이름은 쉼표로 구분, 최대 3항목.
- info_page: 마지막 정보 장. heading 예 "영화 정보", "전시 정보". rows 는 일정, 장소/극장, 감독/출연, 러닝타임/등급, 수입/배급 중 보도자료에 있는 것만, 4~6줄.
- credit: 이미지 제공처를 "©제공처" 형식으로(예 ©TMDB, ©마노엔터테인먼트). 모르면 보도자료의 수입·배급·주최사.
- caption: 인스타 본문 3~5문장 + 마지막 줄에 개봉일·기간 정보. hashtags 는 # 없이 6~10개.
- outside_facts: 보도자료에 없는 사실을 썼다면 그 문장을 여기에 적습니다(사람이 확인). 없으면 빈 배열.

문체
- 보도자료를 요약·각색해 해설하는 톤. '~합니다/~입니다', '~는데요'를 섞은 존댓말. 홍보 문구·감탄사·이모지 금지.
- 표기: 본문의 작품명은 〈작품명〉, 책은 『』, 매체는 《》. 가운뎃점(·) 대신 쉼표.

이미지
- 이미지는 0부터 번호가 붙어 파일명 순서대로 주어집니다(총 {len(images)}장). 장 순서는 가능하면 이미지 순서를 따르고, 커버는 가장 강한 비주얼.
- focus 는 [x, y] (0~1). 잘라낼 때 남길 중심점. 인물 얼굴이 글자나 정보 박스(우상단)에 가리지 않게.

문체 참고 예시 (분량, 톤만 참고)
{STYLE_EXAMPLE}"""
    content = [_image_block(p) for p in images[:10]]
    text = (f"작품: {item['title']} ({item['kind']}), {item['key_date_type']} {item['key_date']}"
            f"{' ~ ' + item['end_date'] if item.get('end_date') else ''}, 발행처 {item['publisher']}\n"
            f"요약: {item['summary']}\n\n보도자료 원문:\n{mail['text']}")
    if feedback:
        text += f"\n\n[담당자 수정 요청]\n{feedback}"
    content.append({"type": "text", "text": text})
    return _call(model, system, content, DRAFT_SCHEMA, effort="high", max_tokens=16000)
