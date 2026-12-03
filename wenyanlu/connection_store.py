"""Persist connection settings in SQLite and optional credentials in macOS Keychain."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4


_FIELDS = ("label", "provider", "model", "base", "protocol")
_TARGET = ("provider", "base", "protocol")
_SERVICE = "org.wenyanlu.model-api"


def _keychain():
    if sys.platform == "darwin":
        try:
            from keyring.backends.macOS import Keyring
        except (ImportError, OSError):
            return None
        return Keyring()
    return None


class ConnectionStore:
    def __init__(self, path: Path | None = None, *, keychain=None):
        if path is None:
            if sys.platform == "darwin":
                folder = Path.home() / "Library" / "Application Support" / "WenYanLu"
            else:
                folder = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "wenyanlu"
            path = folder / "connections.sqlite3"
        self.path = Path(path)
        self._keys = _keychain() if keychain is None else keychain

    @property
    def can_remember_key(self):
        return self._keys is not None

    @contextmanager
    def _database(self, *, write=False):
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
                db.row_factory = sqlite3.Row
                db.execute("""CREATE TABLE IF NOT EXISTS connections (
                    id TEXT PRIMARY KEY, label TEXT NOT NULL, provider TEXT NOT NULL,
                    model TEXT NOT NULL, base TEXT NOT NULL, protocol TEXT NOT NULL,
                    has_key INTEGER NOT NULL)""")
                # Serialize concurrent writes and credential changes, including from other GUI instances.
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
                if db.in_transaction:
                    db.commit()
        except (sqlite3.Error, OSError):
            raise ValueError("无法读写本机 API 配置，请检查配置目录及其权限。") from None

    @staticmethod
    def _public(row):
        return {"id": row["id"], **{k: row[k] for k in _FIELDS}, "has_key": bool(row["has_key"])}

    @staticmethod
    def _account(row):
        # A credential for one endpoint must not be sent to an edited endpoint.
        target = json.dumps([row[k] for k in _TARGET], ensure_ascii=False).encode()
        return row["id"] + "-" + hashlib.sha256(target).hexdigest()

    def _credential(self, action, account, *args):
        if self._keys is None:
            raise ValueError("保存或读取密钥需要 macOS 钥匙串和 keyring。也可取消记住密钥，仅保存配置。")
        try:
            return getattr(self._keys, action)(_SERVICE, account, *args)
        except Exception:
            # Backend exceptions may include private account or request details.
            raise ValueError("无法访问 macOS 钥匙串，请检查钥匙串是否已解锁并允许访问。") from None

    def _commit(self, db, changes):
        """Compensate completed Keychain writes if a later write or SQL commit fails."""
        undo = []
        try:
            for account, value in changes.items():
                old = self._credential("get_password", account)
                if old == value:
                    continue
                if value is None:
                    self._credential("delete_password", account)
                else:
                    self._credential("set_password", account, value)
                undo.append((account, old))
            db.commit()
        except Exception:
            for account, old in reversed(undo):
                if old is None:
                    self._credential("delete_password", account)
                else:
                    self._credential("set_password", account, old)
            raise

    def list(self):
        with self._database() as db:
            rows = db.execute("SELECT * FROM connections ORDER BY label COLLATE NOCASE, id")
            return [self._public(row) for row in rows]

    @staticmethod
    def _find(db, profile_id):
        row = db.execute("SELECT * FROM connections WHERE id = ?", (profile_id,)).fetchone()
        if row is None:
            raise ValueError("该 API 配置已删除或不存在，请重新选择。")
        return row

    def save(self, profile_id, label, settings, remember_key):
        if not isinstance(label, str) or not label.strip():
            raise ValueError("请填写配置名称。")
        if not isinstance(remember_key, bool):
            raise ValueError("记住密钥选项无效。")
        with self._database(write=True) as db:
            previous = self._find(db, profile_id) if profile_id else None
            row = {k: settings[k] for k in _TARGET + ("model",)}
            row.update(id=profile_id or uuid4().hex, label=label.strip(), has_key=remember_key)
            account = self._account(row)
            old_account = self._account(previous) if previous and previous["has_key"] else None
            key = settings.get("key", "")
            changes = {}
            if remember_key:
                if not self.can_remember_key:
                    raise ValueError("当前环境无法保存密钥，请取消记住密钥，仅保存配置。")
                if key:
                    changes[account] = key
                elif old_account != account or not self._credential("get_password", account):
                    raise ValueError("请为此接口输入要记住的 API Key。")
            if old_account and (not remember_key or old_account != account):
                changes[old_account] = None
            db.execute("""INSERT OR REPLACE INTO connections
                (id, label, provider, model, base, protocol, has_key)
                VALUES (:id, :label, :provider, :model, :base, :protocol, :has_key)""", row)
            self._commit(db, changes)
            return self._public(row)

    def delete(self, profile_id):
        with self._database(write=True) as db:
            old = self._find(db, profile_id)
            db.execute("DELETE FROM connections WHERE id = ?", (profile_id,))
            self._commit(db, {self._account(old): None} if old["has_key"] else {})

    def resolve(self, profile_id, settings):
        result = dict(settings)
        if not profile_id:
            return result
        # Hold the same lock as save/delete until the matching credential has been read.
        with self._database(write=True) as db:
            row = self._find(db, profile_id)
            if result.get("key") or not row["has_key"] or any(row[k] != result.get(k) for k in _TARGET):
                return result
            result["key"] = self._credential("get_password", self._account(row))
            if not result["key"]:
                raise ValueError("钥匙串中已无此密钥，请重新填写 API Key。")
        return result
