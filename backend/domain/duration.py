"""Fit work-unit and distance effects with robust Theil–Sen regression."""
from hashlib import sha256
import json

import numpy as np
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb
from sklearn.linear_model import TheilSenRegressor

from core.errors import DomainError
from domain import spans


class History(BaseModel):
    code: str = Field(pattern=spans.Code)
    kind: spans.ServiceKind
    units: int = Field(ge=1,le=30)
    distance_km: float = Field(ge=0,le=25,allow_inf_nan=False)
    actual_minutes: float = Field(gt=0,le=480,allow_inf_nan=False)


def register(conn,item):
    return conn.execute("INSERT INTO reference_spans VALUES(%s,%s,%s,%s,%s) RETURNING *",
                        (item.code,item.kind,item.units,item.distance_km,item.actual_minutes)).fetchone()


def estimate(conn, code):
    span=spans.get(conn,code)
    rows=conn.execute("SELECT * FROM reference_spans WHERE kind=%s ORDER BY code",(span["kind"],)).fetchall()
    if len(rows)<16:
        raise DomainError(409,"This service class lacks 16 measured work periods")
    X=np.array([[row["units"],row["distance_km"]] for row in rows])
    y=np.array([row["actual_minutes"] for row in rows])
    request=np.array([span["units"],span["distance_km"]])
    if np.linalg.matrix_rank(X-X.mean(axis=0))<2 or np.any(request<X.min(axis=0)) or np.any(request>X.max(axis=0)):
        raise DomainError(409,"Service work units or distance lack in-range independent evidence")
    model=TheilSenRegressor(random_state=66,max_subpopulation=1500,n_jobs=1).fit(X,y)
    expected=float(model.predict([request])[0])
    payload={"expected_minutes":round(expected,3),"support":len(rows),
             "minutes_per_unit":round(float(model.coef_[0]),5),
             "minutes_per_km":round(float(model.coef_[1]),5)}
    digest=sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
    return conn.execute(
        "INSERT INTO duration_estimates(span,expected,corpus_sha256) VALUES(%s,%s,%s) RETURNING *",
        (code,Jsonb(payload),digest),
    ).fetchone()


def get(conn,ident):
    row=conn.execute("SELECT * FROM duration_estimates WHERE id=%s",(ident,)).fetchone()
    if row is None:
        raise DomainError(404,"Service duration estimate not found")
    return row
