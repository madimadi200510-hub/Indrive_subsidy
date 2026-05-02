import os
import math
import numpy as np
import pandas as pd
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
from openai import OpenAI

from data_processor import load_raw_data, build_producer_profiles, get_overall_stats
from model import SubsidyScoringModel

load_dotenv()

# ---------------------------------------------------------------------------
# AI Client (xAI Grok or Groq fallback)
# ---------------------------------------------------------------------------
GROK_API_KEY = os.getenv("GROK_API_KEY", "").strip()
ai_client: Optional[OpenAI] = None
ai_model = "grok-beta" # Default for xAI

if GROK_API_KEY and not GROK_API_KEY.startswith("xai-YOUR"):
    # Clean the key (remove xai- prefix if UI added it but it's a gsk_ key)
    actual_key = GROK_API_KEY
    if actual_key.startswith("xai-gsk_"):
        actual_key = actual_key.replace("xai-", "")
    
    base_url = "https://api.x.ai/v1"
    
    # Detect if it's a Groq key (Groq uses gsk_ prefix)
    if actual_key.startswith("gsk_"):
        base_url = "https://api.groq.com/openai/v1"
        ai_model = "llama-3.3-70b-versatile"
    
    try:
        ai_client = OpenAI(api_key=actual_key, base_url=base_url)
    except Exception as e:
        print(f"OpenAI Init Error: {e}")
        ai_client = None

# ---------------------------------------------------------------------------
# App state
# ---------------------------------------------------------------------------
app_state: dict = {}

SCORE_LABELS = {
    (80, 101): ("Отличный", "excellent"),
    (65, 80):  ("Высокий",  "high"),
    (45, 65):  ("Средний",  "medium"),
    (0,  45):  ("Низкий",   "low"),
}

def _score_label(score: float) -> tuple[str, str]:
    for (lo, hi), labels in SCORE_LABELS.items():
        if lo <= score < hi:
            return labels
    return ("Низкий", "low")


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Loading data...")
    df = load_raw_data()
    profiles = build_producer_profiles(df)
    print(f"{len(df):,} applications | {len(profiles):,} producers")

    print("Training model...")
    scoring_model = SubsidyScoringModel()
    final_scores, composite_scores, X_features, profiles_enc = scoring_model.train(profiles)

    profiles['final_score']     = final_scores
    profiles['composite_score'] = composite_scores
    profiles['score_label_ru'], profiles['score_label'] = zip(
        *profiles['final_score'].apply(_score_label)
    )

    # Precompute SHAP for top 100 producers (cached for speed)
    print("Precomputing SHAP for top producers...")
    top_idx = profiles.nlargest(100, 'final_score').index
    shap_cache: dict = {}
    for i, idx in enumerate(top_idx[:60]):
        row_x = X_features.loc[[idx]]
        pid   = profiles.loc[idx, 'producer_id']
        try:
            shap_cache[pid] = scoring_model.get_shap_explanation(row_x)
        except Exception:
            pass

    stats = get_overall_stats(df, profiles)
    stats['avg_score'] = round(float(profiles['final_score'].mean()), 1)

    app_state.update({
        'df':            df,
        'profiles':      profiles,
        'profiles_enc':  profiles_enc,
        'X_features':    X_features,
        'model':         scoring_model,
        'stats':         stats,
        'shap_cache':    shap_cache,
    })
    print("Server ready!")
    yield


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="Subsidy Scoring API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def root():
    return FileResponse("static/index.html")


# ---------------------------------------------------------------------------
# API – stats
# ---------------------------------------------------------------------------
@app.get("/api/stats")
def api_stats():
    s = app_state['stats'].copy()
    # Convert numpy types for JSON
    def _convert(obj):
        if isinstance(obj, (np.integer,)):  return int(obj)
        if isinstance(obj, (np.floating,)): return float(obj)
        if isinstance(obj, dict):           return {k: _convert(v) for k, v in obj.items()}
        return obj
    return JSONResponse(_convert(s))


# ---------------------------------------------------------------------------
# API – applicants list
# ---------------------------------------------------------------------------
@app.get("/api/applicants")
def api_applicants(
    page:      int   = Query(1, ge=1),
    per_page:  int   = Query(20, ge=1, le=100),
    region:    str   = Query(None),
    direction: str   = Query(None),
    min_score: float = Query(0),
    sort_by:   str   = Query("final_score"),
    sort_dir:  str   = Query("desc"),
):
    profiles = app_state['profiles'].copy()

    if region:    profiles = profiles[profiles['primary_region'] == region]
    if direction: profiles = profiles[profiles['primary_direction'] == direction]
    profiles = profiles[profiles['final_score'] >= min_score]

    ascending = sort_dir == "asc"
    if sort_by in profiles.columns:
        profiles = profiles.sort_values(sort_by, ascending=ascending)

    total = len(profiles)
    start = (page - 1) * per_page
    page_data = profiles.iloc[start : start + per_page]

    def _row(r):
        label_ru, label = _score_label(float(r['final_score']))
        return {
            'id':                str(r['producer_id']),
            'score':             round(float(r['final_score']), 1),
            'composite_score':   round(float(r['composite_score']), 1),
            'score_label':       label,
            'score_label_ru':    label_ru,
            'success_rate':      round(float(r['success_rate']) * 100, 1),
            'total_applications': int(r['total_applications']),
            'total_amount':      round(float(r['total_amount']), 0),
            'avg_amount':        round(float(r['avg_amount']), 0),
            'direction':         str(r['primary_direction']),
            'region':            str(r['primary_region']),
            'district':          str(r['primary_district']),
            'months_active':     round(float(r['months_active']), 1),
            'avg_compliance':    round(float(r['avg_compliance']), 2),
            'stability':         round(float(r['stability']), 2),
        }

    return JSONResponse({
        'total':    total,
        'page':     page,
        'per_page': per_page,
        'pages':    math.ceil(total / per_page),
        'data':     [_row(r) for _, r in page_data.iterrows()],
    })


# ---------------------------------------------------------------------------
# API – single producer detail
# ---------------------------------------------------------------------------
@app.get("/api/applicant/{producer_id}")
def api_applicant_detail(producer_id: str):
    profiles   = app_state['profiles']
    X_features = app_state['X_features']
    df         = app_state['df']

    mask = profiles['producer_id'] == producer_id
    if not mask.any():
        return JSONResponse({'error': 'Not found'}, status_code=404)

    row = profiles[mask].iloc[0]
    idx = profiles[mask].index[0]

    # SHAP
    shap_vals = app_state['shap_cache'].get(producer_id)
    if not shap_vals:
        try:
            row_x     = X_features.loc[[idx]]
            shap_vals = app_state['model'].get_shap_explanation(row_x)
            app_state['shap_cache'][producer_id] = shap_vals
        except Exception:
            shap_vals = {}

    # Application history
    hist_df = df[df['producer_id'] == producer_id].sort_values('date', ascending=False)
    history = [
        {
            'date':         str(h['date'])[:10] if pd.notna(h['date']) else '',
            'direction':    str(h['direction']),
            'subsidy_name': str(h['subsidy_name'])[:90],
            'status':       str(h['status']),
            'amount':       float(h['amount']) if pd.notna(h['amount']) else 0,
            'norm':         float(h['norm'])   if pd.notna(h['norm'])   else 0,
        }
        for _, h in hist_df.head(15).iterrows()
    ]

    label_ru, label = _score_label(float(row['final_score']))
    return JSONResponse({
        'id':                 producer_id,
        'score':              round(float(row['final_score']), 1),
        'composite_score':    round(float(row['composite_score']), 1),
        'score_label':        label,
        'score_label_ru':     label_ru,
        'success_rate':       round(float(row['success_rate']) * 100, 1),
        'total_applications': int(row['total_applications']),
        'success_count':      int(row['success_count']),
        'rejection_count':    int(row['rejection_count']),
        'total_amount':       round(float(row['total_amount']), 0),
        'avg_amount':         round(float(row['avg_amount']), 0),
        'direction':          str(row['primary_direction']),
        'region':             str(row['primary_region']),
        'district':           str(row['primary_district']),
        'months_active':      round(float(row['months_active']), 1),
        'direction_count':    int(row['direction_count']),
        'shap_values':        shap_vals,
        'history':            history,
        'avg_compliance':     round(float(row['avg_compliance']), 2),
        'stability':          round(float(row['stability']), 2),
    })


# ---------------------------------------------------------------------------
# API – Grok AI explanation
# ---------------------------------------------------------------------------
@app.get("/api/explain/{producer_id}")
def api_explain(producer_id: str):
    """Ask Grok to generate a natural-language explanation for this producer's score."""
    profiles = app_state['profiles']
    mask = profiles['producer_id'] == producer_id
    if not mask.any():
        return JSONResponse({'error': 'Not found'}, status_code=404)

    row       = profiles[mask].iloc[0]
    shap_vals = app_state['shap_cache'].get(producer_id, {})

    if not ai_client:
        # Fallback: rule-based explanation
        return JSONResponse({'explanation': _build_fallback_explanation(row)})

    shap_text = "\n".join(
        f"  - {k}: {'+' if v > 0 else ''}{v:.3f}"
        for k, v in sorted(shap_vals.items(), key=lambda x: abs(x[1]), reverse=True)[:5]
    )

    prompt = f"""Ты — старший аналитик системы распределения агро-субсидий. 
Твоя задача: Составить ПОДРОБНЫЙ аналитический отчет для комиссии на основе скоринговых данных производителя.

ДАННЫЕ ПРОИЗВОДИТЕЛЯ:
- Итоговый балл: {float(row['final_score']):.1f} / 100
- Доля одобрений: {float(row['success_rate'])*100:.1f}%
- Опыт (активность): {float(row['months_active']):.1f} мес.
- Регион: {row['primary_region']}
- Направление: {row['primary_direction']}
- Общая сумма полученных субсидий: {float(row['total_amount']):,.0f} ₸

МАТЕМАТИЧЕСКИЕ ПРИЧИНЫ (Факторы SHAP):
{shap_text}

СТРУКТУРА ОТВЕТА (ОБЯЗАТЕЛЬНО):
1. **Общий вердикт**: Насколько надежен производитель?
2. **Анализ сильных и слабых сторон**: Разбери почему балл именно такой, опираясь на факторы SHAP.
3. **Оценка рисков**: Какие риски могут возникнуть при выделении средств?
4. **Итоговая рекомендация**: Рекомендовать ли к выплате и на каких условиях?

Будь строгим, профессиональным, используй финансовую терминологию. Ответь на РУССКОМ. Избегай общих фраз, пиши по существу данных."""

    try:
        response = ai_client.chat.completions.create(
            model=ai_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=650,
            temperature=0.3,
        )
        explanation = response.choices[0].message.content.strip()
    except Exception as e:
        print(f"AI ERROR for {producer_id}: {str(e)}")
        explanation = _build_fallback_explanation(row)

    return JSONResponse({'explanation': explanation})

def _build_fallback_explanation(row: pd.Series) -> str:
    """Provides a detailed, structured internal report if the AI engine is offline."""
    score = float(row['final_score'])
    sr    = float(row['success_rate']) * 100
    comp  = float(row['avg_compliance']) * 100
    stab  = float(row['stability'])
    
    analysis = []
    
    # Verdict
    if score >= 80:
        verdict = f"**Вердикт**: Высокая надежность ({score:.1f}/100)."
    elif score >= 60:
        verdict = f"**Вердикт**: Средняя надежность ({score:.1f}/100)."
    else:
        verdict = f"**Вердикт**: Низкая надежность ({score:.1f}/100). Требуется особый контроль."
    analysis.append(verdict)
    
    # Breakdown
    details = f"**Анализ**: Коэффициент одобрения заявок составляет {sr:.1f}%. "
    if stab > 0.8:
        details += "Демонстрирует высокую стабильность подачи и исполнения заявок. "
    else:
        details += "Наблюдается некоторая волатильность в истории обращений. "
        
    details += f"Средний уровень соответствия нормативам по направлению '{row['primary_direction']}': {comp:.1f}%."
    analysis.append(details)
    
    # Recommendation
    if score >= 70:
        rec = "**Рекомендация**: Одобрить в упрощенном порядке. Риски минимальны."
    elif score >= 50:
        rec = "**Рекомендация**: Одобрить при условии предоставления актуальных фотоотчетов целевого использования."
    else:
        rec = "**Рекомендация**: Отложить выплату до полевого аудита. Обнаружены аномалии в запрашиваемых суммах."
    analysis.append(rec)

    footer = "\n\n*(ВНИМАНИЕ: Данный отчет сформирован локальным экспертным алгоритмом, так как удаленный AI-модуль временно недоступен).* "
    return "\n\n".join(analysis) + footer


@app.post("/api/explain-custom")
async def api_explain_custom(body: dict):
    """AI explanation for a custom scoring result."""
    score = body.get('score', 50)
    
    if not ai_client:
        return JSONResponse({'explanation': (
            f"Балл заявки: {score}/100. "
            "Рекомендуется детальное изучение технических документов хозяйства перед вынесением решения."
        )})

    prompt = f"""Ты — AI-аналитик системы распределения государственных субсидий Казахстана.
Оцени заявку нового производителя и дай рекомендацию для комиссии (3-4 предложения).

Параметры заявки:
- Регион: {body.get('region', 'не указан')}
- Направление: {body.get('direction', 'не указано')}
- Сумма: {float(body.get('amount', 0)):,.0f} тенге
- Скоринговый балл системы: {score} / 100
- Факторы SHAP: {body.get('shap_text', 'не доступны')}

Ответь на РУССКОМ. Будь строгим и экспертным. Оцени риски и потенциал."""

    try:
        response = ai_client.chat.completions.create(
            model=ai_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=300,
            temperature=0.4,
        )
        return JSONResponse({'explanation': response.choices[0].message.content.strip()})
    except Exception as e:
        return JSONResponse({'explanation': f"Скоринг завершен с баллом {score}/100. Рекомендация ИИ временно недоступна (Fallback активирован)."})

    try:
        response = ai_client.chat.completions.create(
            model=ai_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=300,
            temperature=0.4,
        )
        return JSONResponse({'explanation': response.choices[0].message.content.strip()})
    except Exception as e:
        return JSONResponse({'explanation': f"Скоринг завершен с баллом {score}/100. Рекомендация ИИ временно недоступна."})


# ---------------------------------------------------------------------------
# API – score new application
# ---------------------------------------------------------------------------
class NewApplicationRequest(BaseModel):
    region:              Optional[str]   = None
    direction:           Optional[str]   = None
    norm:                Optional[float] = 10000
    amount:              Optional[float] = 0
    total_applications:  Optional[int]   = 1
    success_rate:        Optional[float] = 0.5
    mortality_rate:      Optional[float] = 0.02
    animal_count:        Optional[int]   = 10
    pasture_area:        Optional[float] = 100

@app.post("/api/score-new")
def api_score_new(req: NewApplicationRequest):
    score, shap_vals = app_state['model'].score_new_application(req.model_dump())
    label_ru, label  = _score_label(score)
    shap_text = "\n".join(
        f"{k}: {'+' if v>0 else ''}{v:.3f}"
        for k, v in sorted(shap_vals.items(), key=lambda x: abs(x[1]), reverse=True)[:5]
    )
    return JSONResponse({
        'score':          score,
        'score_label':    label,
        'score_label_ru': label_ru,
        'shap_values':    shap_vals,
        'shap_text':      shap_text,
        'recommendation': label_ru + " приоритет",
    })


# ---------------------------------------------------------------------------
# API – chart data
# ---------------------------------------------------------------------------
@app.get("/api/charts/directions")
def chart_directions():
    df = app_state['df']
    result = (
        df.groupby('direction')
        .agg(count=('amount', 'count'), total_amount=('amount', 'sum'))
        .reset_index()
        .rename(columns={'direction': 'name'})
        .sort_values('count', ascending=False)
        .to_dict('records')
    )
    for r in result:
        r['total_amount'] = round(float(r['total_amount']), 0)
    return JSONResponse(result)


@app.get("/api/charts/regions")
def chart_regions():
    df = app_state['df']
    result = (
        df.groupby('region')
        .agg(count=('amount', 'count'), total_amount=('amount', 'sum'))
        .reset_index()
        .rename(columns={'region': 'name'})
        .sort_values('total_amount', ascending=False)
        .to_dict('records')
    )
    for r in result:
        r['total_amount'] = round(float(r['total_amount']), 0)
    return JSONResponse(result)


@app.get("/api/charts/statuses")
def chart_statuses():
    df = app_state['df']
    result = df['status'].value_counts().reset_index()
    result.columns = ['name', 'count']
    return JSONResponse(result.to_dict('records'))


@app.get("/api/charts/monthly")
def chart_monthly():
    df = app_state['df'].copy()
    df['month_label'] = df['date'].dt.strftime('%Y-%m')
    result = (
        df.groupby('month_label')
        .agg(count=('amount', 'count'), total=('amount', 'sum'))
        .reset_index()
        .sort_values('month_label')
        .to_dict('records')
    )
    for r in result:
        r['total'] = round(float(r['total']), 0)
    return JSONResponse(result)


@app.get("/api/filters")
def api_filters():
    profiles = app_state['profiles']
    return JSONResponse({
        'regions':    sorted(profiles['primary_region'].dropna().unique().tolist()),
        'directions': sorted(profiles['primary_direction'].dropna().unique().tolist()),
    })


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
