import os

GRPC_HOST = os.getenv("GRPC_HOST", "127.0.0.1")
GRPC_PORT = os.getenv("GRPC_PORT", "50051")
GRPC_TARGET = f"{GRPC_HOST}:{GRPC_PORT}"

# Deadline estricto de 3.5 segundos exigido por el diseño distribuido
GRPC_TIMEOUT_SECONDS = float(os.getenv("GRPC_TIMEOUT_SECONDS", "3.5"))