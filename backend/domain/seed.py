"""Synthetic volunteers and robust-duration references with gross outliers."""
from domain import modeling


def seed(conn):
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO members(code,circle) VALUES(%s,%s) ON CONFLICT DO NOTHING",[
            ("MEM-LIN","Park South"),("MEM-SU","Park South"),("MEM-WEI","Park South"),("MEM-AN","North Gate"),
        ])
        rows=[]
        for kind in ("books","supplies"):
            for i in range(32):
                units=1+(i*7)%10
                distance=.5+((i*13)%43)*.2
                minutes=10+4*units+3*distance
                if i in {7,20}:
                    minutes+=150
                rows.append((f"{kind.upper()}-{i:02}",kind,units,round(distance,3),round(minutes,3)))
        cur.executemany("INSERT INTO reference_spans VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",rows)
    for kind in modeling.KINDS:
        if not conn.execute(
            "SELECT 1 FROM duration_models WHERE kind=%s AND status='active'", (kind,)
        ).fetchone():
            modeling.bootstrap(conn, kind)
