import os

from pymongo import MongoClient

# In Docker this points to the parcel-db MongoDB container.
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "parceldb")

# tz_aware=True: dates read back from MongoDB are UTC-aware, like the ones the service writes.
client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000, tz_aware=True)
db = client[MONGO_DB]
parcels = db["parcels"]
