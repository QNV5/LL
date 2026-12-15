"""Project usage ledger. No prompts, outputs or provider credentials are logged."""
import json
import sqlite3
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import date

from archive_app.common import Error
from archive_app.domain import core

_scope=ContextVar('usage_scope',default=None)


def init(db):
    db.executescript("""CREATE TABLE IF NOT EXISTS ai_usage(
        id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),day TEXT NOT NULL,
        feature TEXT NOT NULL,model TEXT NOT NULL,received INTEGER NOT NULL DEFAULT 0,
        input INTEGER NOT NULL,output INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS usage_day ON ai_usage(project_id,day);
        CREATE TABLE IF NOT EXISTS model_rates(
        project_id TEXT NOT NULL REFERENCES projects(id),model TEXT NOT NULL,
        input_rate REAL NOT NULL,output_rate REAL NOT NULL,PRIMARY KEY(project_id,model));""")


@contextmanager
def scope(path,project,feature):
    token=_scope.set((path,project,feature) if project else None)
    try: yield
    finally: _scope.reset(token)


def total(db,p):
    return db.execute('SELECT coalesce(sum(input+output),0) FROM ai_usage WHERE project_id=? AND day=?',
                      (p,date.today().isoformat())).fetchone()[0]


def reserve(model,payload):
    if not _scope.get(): return None
    path,p,feature=_scope.get()
    from archive_app.ai.chat_context import estimate
    amount=estimate(core._json(payload))
    with closing(sqlite3.connect(path,timeout=15)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT daily_tokens FROM projects WHERE id=? AND deleted_at IS NULL',(p,)).fetchone()
        if not row: raise Error(404,'项目不可用')
        remaining=row[0]-total(db,p)-amount if row[0] else None
        if remaining is not None and remaining<=0:
            raise Error(429,'今日 Token 可用额度不足，已暂停模型调用。可调整项目额度或明日重试，正常编辑不受影响。')
        key=core.new_id()
        db.execute('INSERT INTO ai_usage(id,project_id,day,feature,model,input) VALUES(?,?,?,?,?,?)',
                   (key,p,date.today().isoformat(),feature,model,amount))
        return path,key,amount,remaining


def finish(ticket,result,output=''):
    if not ticket: return
    from archive_app.ai.chat_context import estimate
    path,key,amount,_=ticket
    usage=result.get('usage') or result.get('usageMetadata') or {}
    if not isinstance(usage,dict): usage={}
    incoming=usage.get('input_tokens',usage.get('prompt_tokens',usage.get('promptTokenCount')))
    outgoing=usage.get('output_tokens',usage.get('completion_tokens',usage.get('candidatesTokenCount')))
    actual=all(type(n) is int and 0<=n<2**40 for n in (incoming,outgoing))
    if not actual: incoming,outgoing=amount,estimate(output)
    with closing(sqlite3.connect(path,timeout=15)) as db,db:
        db.execute('UPDATE ai_usage SET received=?,input=?,output=? WHERE id=?',(actual,incoming,outgoing,key))


def handle(db,method,parts,body):
    if len(parts)!=3 or parts[0]!='projects' or parts[2]!='usage': return NotImplemented
    p=parts[1]
    project=core.get_project(db,p,write=method!='GET')
    if method=='PATCH':
        rates=[body.get(k) for k in ('input_rate','output_rate')]
        if not all(type(v) in (int,float) and 0<=v<=10**7 for v in rates): raise Error(422,'单位价格无效')
        db.execute('INSERT OR REPLACE INTO model_rates VALUES(?,?,?,?)',(p,core._text(body.get('model'),'模型',200,True),*rates))
    elif method!='GET': return NotImplemented
    rows=[dict(row) for row in db.execute("""SELECT u.day,u.model,u.feature,u.received,count(*) AS calls,
            sum(u.input) AS input,sum(u.output) AS output,r.input_rate,r.output_rate,
            (sum(u.input)*r.input_rate+sum(u.output)*r.output_rate)/1000000 AS cost
            FROM ai_usage u LEFT JOIN model_rates r ON r.project_id=u.project_id AND u.model=r.model
            WHERE u.project_id=? GROUP BY u.day,u.model,u.feature,u.received ORDER BY u.day DESC""",(p,))]
    return {'rows':rows,'today':total(db,p),'limit':project['daily_tokens']}
