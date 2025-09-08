from pinecone import Pinecone
from dotenv import load_dotenv
import os

load_dotenv()  # load .env file

api_key = os.getenv("PINECONE_API_KEY")
index_name = os.getenv("PINECONE_INDEX_NAME")

if not api_key or not index_name:
    raise SystemExit("Missing API key or index name")

pc = Pinecone(api_key=api_key)
desc = pc.describe_index(index_name)
print(desc)
