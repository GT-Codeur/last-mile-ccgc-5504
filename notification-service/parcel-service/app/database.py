import os

from pymongo import MongoClient

# In Docker this points to the parcel-db MongoDB container.
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "parceldb")

client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
db = client[MONGO_DB]
parcels = db["parcels"]
