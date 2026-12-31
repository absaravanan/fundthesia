import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from services.evals import supplemental as service


def artifact(tmp_path):
    directory = tmp_path / 'eval'; directory.mkdir()
    evidence = directory / 'evidence.json'; evidence.write_text('{"count":0}')
    data = {'kind':'forecast','title':'Backtest readiness','status':'not_evaluated','method':'Count retained inputs','evaluator_type':'code','summary':'No retained prices','metrics':[{'label':'Prices','value':'0','detail':'No returns calculated'}],'limitations':['Not a return backtest'],'tables':[],'details':{},'input_hashes':{'eval/evidence.json':hashlib.sha256(evidence.read_bytes()).hexdigest()}}
    path = directory / 'results.json'; path.write_text(json.dumps(data))
    return path, data


def test_import_is_bound_and_idempotent(tmp_path,monkeypatch):
    path,data=artifact(tmp_path)
    payload=service.load_study(path,root=tmp_path,source_workspace='frontier')
    monkeypatch.setattr(service,'workspace_id',lambda:'frontier')
    class DB:
        row=None
        def get(self,*args):return self.row
        def add(self,row):self.row=row
        def flush(self):self.row.created_at=datetime.now(timezone.utc)
    db=DB(); first,created=service.import_study(db,payload);second,duplicate=service.import_study(db,payload)
    assert created and not duplicate and first is second and first.passed is None
    assert first.level=='forecast' and first.visibility=='workspace'


def test_tamper_and_path_escape_rejected(tmp_path):
    path,data=artifact(tmp_path)
    (tmp_path/'eval/evidence.json').write_text('{}')
    with pytest.raises(ValueError,match='hash mismatch'):service.load_study(path,root=tmp_path,source_workspace='frontier')
    data['input_hashes']={'../secret': 'x'};path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='inside repository'):service.load_study(path,root=tmp_path,source_workspace='frontier')


def test_cross_workspace_and_unknown_kind_rejected(tmp_path,monkeypatch):
    path,_=artifact(tmp_path);payload=service.load_study(path,root=tmp_path,source_workspace='frontier')
    monkeypatch.setattr(service,'workspace_id',lambda:'other')
    with pytest.raises(ValueError,match='workspace'):service.import_study(None,payload)
    with pytest.raises(HTTPException) as error:service.list_studies(None,'arbitrary')
    assert error.value.status_code==404


def test_retained_corruption_refused():
    class DB:
        def scalars(self,query):return [SimpleNamespace(fingerprint='wrong',metrics={})]
    with pytest.raises(HTTPException) as error:service.list_studies(DB(),'workflow')
    assert error.value.status_code==409
