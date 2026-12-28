import pytest
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError, ConfigurationError, InvalidURI, DuplicateKeyError
from app import diagnose_mongo_error, connect, MongoStartupError

@pytest.mark.parametrize('error,stage,expected',[
    (OperationFailure('authentication failed: sensitive credentials',18),'Ping MongoDB','MONGO-AUTH'),
    (OperationFailure('bad auth : authentication failed',8000),'Ping MongoDB','MONGO-AUTH'),
    (OperationFailure('not authorized',13),'Create database indexes','MONGO-PERMISSION'),
    (ServerSelectionTimeoutError('timed out: mongodb://secret@host'),'Ping MongoDB','MONGO-NETWORK'),
    (ConfigurationError('The DNS query name does not exist'),'Read connection URI','MONGO-DNS'),
    (ServerSelectionTimeoutError('SSL handshake failed: certificate verify failed'),'Ping MongoDB','MONGO-TLS'),
    (InvalidURI('mongodb://sensitive'),'Read connection URI','MONGO-URI'),
    (DuplicateKeyError('duplicate value sensitive',11000),'Create database indexes','MONGO-DUPLICATES'),
    (OperationFailure('index conflict',85),'Create database indexes','MONGO-INDEX-CONFLICT'),
])
def test_classify_without_secrets(error,stage,expected):
    result=diagnose_mongo_error(error,stage)
    assert result.code==expected and result.stage==stage
    assert 'sensitive' not in str(result) and 'secret@host' not in str(result)


def test_invalid_uri_stage():
    with pytest.raises(MongoStartupError) as result:
        connect('not-a-uri','bubble_grading')
    assert result.value.code=='MONGO-URI'


def test_ping_and_index_stages(monkeypatch):
    import app
    class FakeClient:
        def __init__(self,*a,**kw):
            self.admin=self
        def __getitem__(self,name): return self
        def command(self,cmd): raise ServerSelectionTimeoutError('timeout mongodb://secret@host')
        def close(self): pass
    monkeypatch.setattr(app.pymongo,'MongoClient',FakeClient)
    with pytest.raises(MongoStartupError) as r:
        connect('mongodb://test-ping-stage:27017','bubble_grading')
    assert r.value.stage=='Ping MongoDB' and r.value.code=='MONGO-NETWORK'

    monkeypatch.setattr(FakeClient,'command',lambda self,cmd:{'ok':1})
    def fail_index(db): raise OperationFailure('not authorized',13)
    monkeypatch.setattr(app,'configure',fail_index)
    with pytest.raises(MongoStartupError) as r:
        connect('mongodb://test-index-stage:27017','bubble_grading')
    assert r.value.stage=='Create database indexes' and r.value.code=='MONGO-PERMISSION'
