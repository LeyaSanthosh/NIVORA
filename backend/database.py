import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from boto3.dynamodb.conditions import Attr


class DatabaseService:
    def __init__(self, app_root):
        self.app_root = Path(app_root)
        self.mode = "Local SQLite"
        self.error = None
        self.message = "Using local SQLite."
        self.table = None
        self._init_backend()

    def _init_backend(self):
        requested_backend = os.getenv("NIVORA_STORAGE", "").strip().lower()
        if requested_backend == "sqlite":
            self.message = "Using local SQLite because NIVORA_STORAGE=sqlite."
            self._init_sqlite()
            return

        access_key = os.getenv("AWS_ACCESS_KEY_ID", "").strip()
        secret_key = os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
        region = (os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "").strip()
        table_name = os.getenv("DYNAMODB_TABLE_NAME", "").strip() or "NivoraData"

        if not region:
            self.error = "DynamoDB was not attempted: set AWS_REGION or AWS_DEFAULT_REGION."
        elif bool(access_key) != bool(secret_key):
            self.error = (
                "DynamoDB was not attempted: configure both AWS_ACCESS_KEY_ID and "
                "AWS_SECRET_ACCESS_KEY, or use a Boto3 credential provider."
            )
        else:
            try:
                kwargs = {"region_name": region}
                if access_key:
                    kwargs["aws_access_key_id"] = access_key
                    kwargs["aws_secret_access_key"] = secret_key
                session_token = os.getenv("AWS_SESSION_TOKEN")
                if session_token:
                    kwargs["aws_session_token"] = session_token

                dynamodb = boto3.resource("dynamodb", **kwargs)
                table = dynamodb.Table(table_name)
                table.load()
                key_schema = {
                    key["KeyType"]: key["AttributeName"]
                    for key in table.key_schema
                }
                if key_schema != {"HASH": "id", "RANGE": "kind"}:
                    self.error = (
                        "DynamoDB table key schema mismatch: expected partition key "
                        "id and sort key kind."
                    )
                else:
                    self.table = table
                    self.table_name = table_name
                    self.mode = "AWS DynamoDB"
                    self.message = f"Connected to DynamoDB table {table_name} in {region}."
                    return
            except (BotoCoreError, ClientError) as exc:
                if isinstance(exc, ClientError):
                    code = exc.response.get("Error", {}).get("Code", "ClientError")
                else:
                    code = type(exc).__name__
                self.error = f"Could not connect to DynamoDB ({code})."

        self._init_sqlite()
        self.message = f"{self.error} Using local SQLite."

    def _init_sqlite(self):
        db_path = os.getenv("SQLITE_DB_PATH")
        self.sqlite_path = (
            Path(db_path) if db_path else self.app_root / "nivora.db"
        )
        if not self.sqlite_path.is_absolute():
            self.sqlite_path = self.app_root / self.sqlite_path
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        with self._sqlite() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS records (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_records_kind ON records(kind)")

    @contextmanager
    def _sqlite(self):
        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def list(self, kind):
        if self.table is not None:
            response = self.table.scan(
                FilterExpression=Attr("kind").eq(kind)
            )
            items = response.get("Items", [])
            while "LastEvaluatedKey" in response:
                response = self.table.scan(
                    FilterExpression=Attr("kind").eq(kind),
                    ExclusiveStartKey=response["LastEvaluatedKey"],
                )
                items.extend(response.get("Items", []))
            return [self._clean(item) for item in items]

        import json

        with self._sqlite() as conn:
            rows = conn.execute(
                "SELECT data FROM records WHERE kind=? ORDER BY created_at DESC",
                (kind,),
            ).fetchall()
            return [json.loads(row["data"]) for row in rows]

    def get(self, kind, record_id):
        if self.table is not None:
            response = self.table.get_item(
                Key={"id": record_id, "kind": kind}
            )
            item = response.get("Item")
            return self._clean(item) if item else None

        import json

        with self._sqlite() as conn:
            row = conn.execute(
                "SELECT data FROM records WHERE id=? AND kind=?", (record_id, kind)
            ).fetchone()
            return json.loads(row["data"]) if row else None

    def create(self, kind, data):
        import json

        now = datetime.now(timezone.utc).isoformat()
        record = dict(data)
        record["id"] = record.get("id") or str(uuid.uuid4())
        record["kind"] = kind
        record["created_at"] = now
        record["updated_at"] = now

        if self.table is not None:
            item = dict(record)
            self.table.put_item(Item=item)
            return self._clean(item)

        with self._sqlite() as conn:
            conn.execute(
                "INSERT INTO records (id, kind, data, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (record["id"], kind, json.dumps(record), now, now),
            )
        return record

    def update(self, kind, record_id, data):
        import json

        existing = self.get(kind, record_id)
        if not existing:
            return None
        now = datetime.now(timezone.utc).isoformat()
        record = dict(existing)
        record.update(data)
        record["id"] = record_id
        record["kind"] = kind
        record["updated_at"] = now

        if self.table is not None:
            self.table.put_item(Item=record)
            return self._clean(record)

        with self._sqlite() as conn:
            conn.execute(
                "UPDATE records SET data=?, updated_at=? WHERE id=? AND kind=?",
                (json.dumps(record), now, record_id, kind),
            )
        return record

    def delete(self, kind, record_id):
        if self.table is not None:
            response = self.table.delete_item(
                Key={"id": record_id, "kind": kind},
                ReturnValues="ALL_OLD",
            )
            return bool(response.get("Attributes"))

        with self._sqlite() as conn:
            cursor = conn.execute(
                "DELETE FROM records WHERE id=? AND kind=?", (record_id, kind)
            )
            return cursor.rowcount > 0

    @staticmethod
    def _clean(item):
        if not item:
            return item
        return dict(item)
