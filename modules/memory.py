import os
import sqlite3
import threading
import time
import chromadb


class Memory:
    def __init__(self, db, vec, turns=20):
        os.makedirs(os.path.dirname(db), exist_ok=True)
        self.lock = threading.Lock()
        self.c = sqlite3.connect(db, check_same_thread=False)
        self.n = turns
        self.c.execute("create table if not exists t(id integer primary key,role text,content text,ts real)")
        self.col = chromadb.PersistentClient(path=vec).get_or_create_collection("facts")

    def warm(self):
        """Pierwsze uzycie chromadb pobiera/laduje model embeddingow (sekundy) -
        robimy to przy starcie, a nie w srodku rozmowy."""
        try:
            self.col.upsert(ids=["__warm__"], documents=["rozgrzewka"])
            self.col.delete(ids=["__warm__"])
        except Exception as e:
            print("[WARN] chroma warm-up:", e)

    def add(self, role, content):
        with self.lock:
            self.c.execute("insert into t(role,content,ts) values(?,?,?)", (role, content, time.time()))
            self.c.commit()

    def history(self):
        with self.lock:
            r = self.c.execute("select role,content from t order by id desc limit ?", (self.n,)).fetchall()[::-1]
        return [{"role": a, "content": b} for a, b in r]

    def remember(self, fact):
        with self.lock:
            self.col.add(documents=[fact], ids=[f"f{self.col.count() + 1}_{int(time.time())}"])

    def recall(self, q, k=3):
        with self.lock:
            n = self.col.count()
            return self.col.query(query_texts=[q], n_results=min(k, n))["documents"][0] if n else []
