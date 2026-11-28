import os

import redis

# In Docker this points to the notification-db Redis container.
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=5)
