import importlib
import os
import unittest
from unittest.mock import patch

from starlette.requests import Request
from starlette.responses import Response


class ApiSecurityTests(unittest.IsolatedAsyncioTestCase):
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
                cors.options["allow_origins"],
                ["https://football.example.test"],
            )
            self.assertEqual(cors.options["allow_methods"], ["GET"])
            self.assertEqual(cors.options["allow_headers"], ["Content-Type"])
            self.assertFalse(cors.options["allow_credentials"])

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
