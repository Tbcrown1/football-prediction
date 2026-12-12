import importlib
import os
import sqlite3
import unittest
from unittest.mock import patch

from starlette.requests import Request
from starlette.responses import Response


class ApiSecurityTests(unittest.IsolatedAsyncioTestCase):
    def test_readiness_returns_503_and_closes_unavailable_storage(self):
        from fastapi import HTTPException
        import app.main as main

        class UnavailableConnection:
            closed = False

            def collection(self, _name):
                raise PermissionError("Firestore read denied")

            def close(self):
                self.closed = True

        connection = UnavailableConnection()
        with patch.object(main, "connect", return_value=connection):
            with patch.object(main, "initialize"):
                with self.assertRaises(HTTPException) as raised:
                    main.readiness()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertTrue(connection.closed)

    def test_storage_readiness_checks_sqlite_and_firestore(self):
        import app.main as main

        with sqlite3.connect(":memory:") as connection:
            self.assertEqual(
                main._check_storage_readiness(connection),
                "sqlite",
            )

        class FakeQuery:
            def limit(self, count):
                self.limit_count = count
                return self

            def stream(self):
                return iter([])

        class FakeFirestore:
            def __init__(self):
                self.query = FakeQuery()
                self.collection_name = None

            def collection(self, name):
                self.collection_name = name
                return self.query

        firestore = FakeFirestore()
        self.assertEqual(
            main._check_storage_readiness(firestore),
            "firestore",
        )
        self.assertEqual(firestore.collection_name, "source_snapshots")
        self.assertEqual(firestore.query.limit_count, 1)

    async def test_production_disables_schema_routes_and_sets_security_headers(self):
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "CORS_ORIGINS": "https://football.example.test/",
            },
        ):
            import app.main as main
            main = importlib.reload(main)

            self.assertIsNone(main.app.docs_url)
            self.assertIsNone(main.app.redoc_url)
            self.assertIsNone(main.app.openapi_url)

            cors = next(
                middleware
                for middleware in main.app.user_middleware
                if middleware.cls.__name__ == "CORSMiddleware"
            )
            self.assertEqual(
                cors.kwargs["allow_origins"],
                ["https://football.example.test"],
            )
            self.assertEqual(cors.kwargs["allow_methods"], ["GET"])
            self.assertEqual(cors.kwargs["allow_headers"], ["Content-Type"])
            self.assertFalse(cors.kwargs["allow_credentials"])

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "https",
                "path": "/health",
                "raw_path": b"/health",
                "query_string": b"",
                "headers": [],
                "server": ("football.example.test", 443),
                "client": ("127.0.0.1", 12345),
            }
            request = Request(scope)

            async def call_next(_request):
                return Response("ok")

            response = await main.security_headers(request, call_next)

            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            self.assertEqual(
                response.headers["Referrer-Policy"],
                "strict-origin-when-cross-origin",
            )
            self.assertEqual(
                response.headers["Permissions-Policy"],
                "camera=(), microphone=(), geolocation=()",
            )
            self.assertEqual(
                response.headers["Strict-Transport-Security"],
                "max-age=31536000",
            )

        # Restore module configuration for any other tests in this process.
        import app.main as main
        importlib.reload(main)


if __name__ == "__main__":
    unittest.main()
