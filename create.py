#!/usr/bin/env python
# coding: utf-8

# In[ ]:


get_ipython().system('pip install -q chromadb')
get_ipython().system('pip install -q sentence_transformers')
get_ipython().system('pip install -q fugashi')
get_ipython().system('pip install -q unidic_lite')


# In[ ]:


DATA_CSV = './data.csv'


# In[ ]:


get_ipython().system('ls ./')


# # 類似度計算

# In[ ]:


import chromadb
import pandas as pd
from chromadb.config import Settings
from chromadb.utils import embedding_functions

# CSVファイルの読み込み
df = pd.read_csv(DATA_CSV)


# In[ ]:


# ChromaDBクライアントの初期化(永続化設定)
chroma_client = chromadb.Client(Settings(
    persist_directory="db_ja",  # データを保存するディレクトリ
    is_persistent=True
))

# 日本語BERTの設定
sentence_transformer_ef = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="cl-tohoku/bert-base-japanese-v2"
)

# コレクションの作成
collection = chroma_client.create_collection(
    name="product_search_ja",
    embedding_function=sentence_transformer_ef
)

# IDの生成
ids = [f"id{i}" for i in range(1, len(df) + 1)]

# メタデータの準備
metadatas = [
    {
        "search": row["search"],
        "product_code": row["product_code"],
        "product_name": row["product_name"]
    }
    for _, row in df.iterrows()
]

# データの追加
collection.add(
    documents=df['key'].tolist(),  # keyカラムをドキュメントとして使用
    ids=ids,
    metadatas=metadatas
)

print("日本語BERTを使用したベクトルデータベースの作成が完了しました。")
print(f"登録件数: {len(df)}件")
print("データは'db_ja'ディレクトリに永続化されました。")


# # embedderに日本語BERTを利用

# In[ ]:


import chromadb
import pandas as pd
import random
from chromadb.config import Settings
from chromadb.utils import embedding_functions

# 乱数シードを固定
random.seed(42)

# データ読み込み
df = pd.read_csv(DATA_CSV)

# ランダムに10件選択
sample_size = 10
test_cases = df.sample(n=sample_size, random_state=42)

# ChromaDBクライアント初期化(永続化設定)
chroma_client = chromadb.Client(Settings(
    persist_directory="db_ja",
    is_persistent=True
))

# 日本語BERTの設定
sentence_transformer_ef = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="cl-tohoku/bert-base-japanese-v2"
)

# コレクション取得
collection = chroma_client.get_collection(
    name="product_search_ja",
    embedding_function=sentence_transformer_ef
)

# 結果保存用のリスト
results = []

# 各テストケースで検索実行
for idx, row in test_cases.iterrows():
    query = row['search']
    correct_product_code = row['product_code']

    # 検索実行
    search_results = collection.query(
        query_texts=[query],
        n_results=10
    )

    # 結果を確認
    hit_position = None
    for i, metadata in enumerate(search_results['metadatas'][0]):
        if metadata['product_code'] == correct_product_code:
            hit_position = i + 1
            break

    results.append({
        'query': query,
        'correct_code': correct_product_code,
        'hit_position': hit_position if hit_position else 'Not found'
    })

# 結果をDataFrameに変換
results_df = pd.DataFrame(results)

# 結果表示
print("\nテスト結果 (日本語BERT):")
for idx, row in results_df.iterrows():
    print(f"Query {idx+1}: '{row['query']}' -> ", end='')
    if row['hit_position'] == 'Not found':
        print("Not found in top 10")
    else:
        print(f"Hit at position {row['hit_position']}")

# Hit@10スコア計算
hits = sum(1 for r in results if r['hit_position'] != 'Not found')
hit_rate = hits / sample_size

print(f"\nHit@10 Score: {hit_rate:.2f} ({hits}/{sample_size} queries found)")


# # NN学習

# In[ ]:


import torch
import torch.nn as nn
from transformers import BertModel, BertTokenizer
import pandas as pd
import random

class SimpleProductMatcher(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = BertModel.from_pretrained('bert-base-multilingual-cased')
        self.classifier = nn.Linear(768, 2)
        self.tokenizer = BertTokenizer.from_pretrained('bert-base-multilingual-cased')

    def forward(self, input_text, target_text):
        # 入力と製品名を結合してBERTに入力
        combined = [f"{i} [SEP] {t}" for i, t in zip(input_text, target_text)]

        # トークン化
        encoded = self.tokenizer(
            combined,
            padding=True,
            truncation=True,
            max_length=128,
            return_tensors='pt'
        )

        # BERTの出力を取得
        outputs = self.encoder(
            input_ids=encoded['input_ids'],
            attention_mask=encoded['attention_mask']
        )

        # 分類
        return self.classifier(outputs.pooler_output)

def create_training_data(df):
    training_data = []
    for _, row in df.iterrows():
        training_data.append({
            "input": row["search"],
            "target": row["product_name"],
            "product_id": row["product_code"]
        })
    return training_data

def create_batches(data, labels, batch_size=32):
    # データをシャッフル
    indices = list(range(len(data)))
    random.shuffle(indices)

    # バッチを作成
    for i in range(0, len(data), batch_size):
        batch_indices = indices[i:i + batch_size]
        batch_data = [data[idx] for idx in batch_indices]
        batch_labels = [labels[idx] for idx in batch_indices]

        input_texts = [d[0] for d in batch_data]
        target_texts = [d[1] for d in batch_data]

        yield {
            'input_texts': input_texts,
            'target_texts': target_texts,
            'labels': torch.tensor(batch_labels)
        }

def random_different_product(row, all_products):
    while True:
        random_product = random.choice(all_products)
        if random_product["product_id"] != row["product_id"]:
            return random_product["target"]


# In[ ]:


import torch
import torch.nn as nn
import torch.optim as optim
import pandas as pd
from sklearn.metrics import accuracy_score
import random

# 乱数シードを固定
random.seed(42)
torch.manual_seed(42)

# データの読み込み
df = pd.read_csv(DATA_CSV)
training_data = create_training_data(df)

# モデルとオプティマイザの初期化
model = SimpleProductMatcher()
optimizer = optim.Adam(model.parameters(), lr=2e-5)
criterion = nn.CrossEntropyLoss()

def train():
    model.train()

    # 正例の作成
    positives = [(row["input"], row["target"]) for row in training_data]

    # 負例の作成
    negatives = [(row["input"], random_different_product(row, training_data))
                for row in training_data]

    # 訓練データの準備
    train_data = positives + negatives
    train_labels = [1] * len(positives) + [0] * len(negatives)

    total_loss = 0
    total_batches = 0

    # 学習ループ
    for batch in create_batches(train_data, train_labels):
        optimizer.zero_grad()

        outputs = model(batch['input_texts'], batch['target_texts'])
        loss = criterion(outputs, batch['labels'])

        loss.backward()
        optimizer.step()

        total_loss += loss.item()
        total_batches += 1

    return total_loss / total_batches

def evaluate():
    model.eval()

    # evaluate_search_ja.pyと同じテストケースを使用
    sample_size = 10
    test_cases = df.sample(n=sample_size, random_state=42)

    hits = 0  # ヒット数をカウント
    reciprocal_ranks = []  # MRR計算用の逆順位を保存
    results = []  # 各クエリの結果を保存

    print("\nテスト結果:")
    with torch.no_grad():
        for idx, case in enumerate(test_cases.iterrows(), 1):
            _, row = case
            query = row["search"]
            correct_product_code = row["product_code"]

            # 全製品に対してスコアを計算
            scores = []
            for product in training_data:
                output = model([query], [product["target"]])
                score = torch.softmax(output, dim=1)[0][1].item()  # マッチスコア
                scores.append((score, product["target"], product["product_id"]))

            # スコアでソート
            scores.sort(reverse=True)

            # Top 10でヒットを確認
            hit_position = None
            for pos, (score, name, pid) in enumerate(scores[:10], 1):
                if pid == correct_product_code:
                    hit_position = pos
                    if hit_position <= 10:  # Top 10にヒットした場合
                        hits += 1
                        reciprocal_ranks.append(1.0 / hit_position)  # MRR計算用
                    break

            # ヒットしなかった場合はMRRに0を追加
            if not hit_position:
                reciprocal_ranks.append(0.0)

            print(f"Query {idx}: '{query}' -> ", end='')
            if hit_position:
                print(f"Hit at position {hit_position}")
            else:
                print("Not found in top 10")

    # Hit@10スコア計算
    hit_rate = hits / sample_size
    # MRRスコア計算
    mrr = sum(reciprocal_ranks) / sample_size

    print(f"\nHit@10 Score: {hit_rate:.2f} ({hits}/{sample_size} queries found)")
    print(f"MRR Score: {mrr:.3f}")

    # 詳細な結果を表示
    print("\n詳細:")
    print(f"各クエリの逆順位: {[f'{rr:.3f}' for rr in reciprocal_ranks]}")

# 学習の実行
print("学習を開始します...")
num_epochs = 5
for epoch in range(num_epochs):
    avg_loss = train()
    print(f"Epoch {epoch+1}/{num_epochs}, Average Loss: {avg_loss:.4f}")


# In[ ]:


# モデルの保存
torch.save(model.state_dict(), './product_matcher.pth')
print("\nモデルを保存しました: ./product_matcher.pth")

# 評価の実行
print("\n評価を開始します...")
evaluate()


# In[ ]:





# In[ ]:


def evaluate():
    model.eval()

    # evaluate_search_ja.pyと同じテストケースを使用
    sample_size = 10
    test_cases = df.sample(n=sample_size, random_state=42)

    hits = 0  # ヒット数をカウント
    reciprocal_ranks = []  # MRR計算用の逆順位を保存
    results = []  # 各クエリの結果を保存

    print("\nテスト結果:")
    with torch.no_grad():
        for idx, case in enumerate(test_cases.iterrows(), 1):
            _, row = case
            query = row["search"]
            correct_product_code = row["product_code"]

            # 全製品に対してスコアを計算
            scores = []
            for product in training_data:
                output = model([query], [product["target"]])
                score = torch.softmax(output, dim=1)[0][1].item()  # マッチスコア
                scores.append((score, product["target"], product["product_id"]))

            # スコアでソート
            scores.sort(reverse=True)

            # Top 10でヒットを確認
            hit_position = None
            for pos, (score, name, pid) in enumerate(scores[:10], 1):
                if pid == correct_product_code:
                    hit_position = pos
                    if hit_position <= 10:  # Top 10にヒットした場合
                        hits += 1
                        reciprocal_ranks.append(1.0 / hit_position)  # MRR計算用
                    break

            # ヒットしなかった場合はMRRに0を追加
            if not hit_position:
                reciprocal_ranks.append(0.0)

            print(f"Query {idx}: '{query}' -> ", end='')
            if hit_position:
                print(f"Hit at position {hit_position}")
            else:
                print("Not found in top 10")

    # Hit@10スコア計算
    hit_rate = hits / sample_size
    # MRRスコア計算
    mrr = sum(reciprocal_ranks) / sample_size

    print(f"\nHit@10 Score: {hit_rate:.2f} ({hits}/{sample_size} queries found)")
    print(f"MRR Score: {mrr:.3f}")

    # 詳細な結果を表示
    print("\n詳細:")
    print(f"各クエリの逆順位: {[f'{rr:.3f}' for rr in reciprocal_ranks]}")


# In[ ]:


# 評価の実行
print("\n評価を開始します...")
evaluate()


# # 日本語対応

# In[ ]:





# In[ ]:


import torch
import torch.nn as nn
from transformers import BertModel, BertTokenizer, AutoTokenizer, AutoModel
import pandas as pd
import random

class SimpleProductMatcher(nn.Module):
    def __init__(self):
        super().__init__()
        # self.encoder = BertModel.from_pretrained('bert-base-multilingual-cased')
        self.encoder = AutoModel.from_pretrained('cl-tohoku/bert-base-japanese-v2')

        self.classifier = nn.Linear(768, 2)# cl-tohoku/bert-base-japanese-v2 などの日本語モデルを使用

        # self.tokenizer = BertTokenizer.from_pretrained('bert-base-multilingual-cased')
        # tokenizerも日本語対応が必要
        self.tokenizer = AutoTokenizer.from_pretrained('cl-tohoku/bert-base-japanese-v2')



    def forward(self, input_text, target_text):
        # 入力と製品名を結合してBERTに入力
        combined = [f"{i} [SEP] {t}" for i, t in zip(input_text, target_text)]

        # トークン化
        encoded = self.tokenizer(
            combined,
            padding=True,
            truncation=True,
            max_length=128,
            return_tensors='pt'
        )

        # BERTの出力を取得
        outputs = self.encoder(
            input_ids=encoded['input_ids'],
            attention_mask=encoded['attention_mask']
        )

        # 分類
        return self.classifier(outputs.pooler_output)

def create_training_data(df):
    training_data = []
    for _, row in df.iterrows():
        training_data.append({
            "input": row["search"],
            "target": row["product_name"],
            "product_id": row["product_code"]
        })
    return training_data

def create_batches(data, labels, batch_size=32):
    # データをシャッフル
    indices = list(range(len(data)))
    random.shuffle(indices)

    # バッチを作成
    for i in range(0, len(data), batch_size):
        batch_indices = indices[i:i + batch_size]
        batch_data = [data[idx] for idx in batch_indices]
        batch_labels = [labels[idx] for idx in batch_indices]

        input_texts = [d[0] for d in batch_data]
        target_texts = [d[1] for d in batch_data]

        yield {
            'input_texts': input_texts,
            'target_texts': target_texts,
            'labels': torch.tensor(batch_labels)
        }

def random_different_product(row, all_products):
    while True:
        random_product = random.choice(all_products)
        if random_product["product_id"] != row["product_id"]:
            return random_product["target"]


# In[ ]:


import torch
import torch.nn as nn
import torch.optim as optim
import pandas as pd
from sklearn.metrics import accuracy_score
import random

# 乱数シードを固定
random.seed(42)
torch.manual_seed(42)

# データの読み込み
df = pd.read_csv(DATA_CSV)
training_data = create_training_data(df)

# モデルとオプティマイザの初期化
model = SimpleProductMatcher()
optimizer = optim.Adam(model.parameters(), lr=2e-5)
criterion = nn.CrossEntropyLoss()

def train():
    model.train()

    # 正例の作成
    positives = [(row["input"], row["target"]) for row in training_data]

    # 負例の作成
    negatives = [(row["input"], random_different_product(row, training_data))
                for row in training_data]

    # 訓練データの準備
    train_data = positives + negatives
    train_labels = [1] * len(positives) + [0] * len(negatives)

    total_loss = 0
    total_batches = 0

    # 学習ループ
    for batch in create_batches(train_data, train_labels):
        optimizer.zero_grad()

        outputs = model(batch['input_texts'], batch['target_texts'])
        loss = criterion(outputs, batch['labels'])

        loss.backward()
        optimizer.step()

        total_loss += loss.item()
        total_batches += 1

    return total_loss / total_batches



# In[ ]:


def evaluate():
    model.eval()

    # evaluate_search_ja.pyと同じテストケースを使用
    sample_size = 10
    test_cases = df.sample(n=sample_size, random_state=42)

    hits = 0  # ヒット数をカウント
    reciprocal_ranks = []  # MRR計算用の逆順位を保存
    results = []  # 各クエリの結果を保存

    print("\nテスト結果:")
    with torch.no_grad():
        for idx, case in enumerate(test_cases.iterrows(), 1):
            _, row = case
            query = row["search"]
            correct_product_code = row["product_code"]

            # 全製品に対してスコアを計算
            scores = []
            for product in training_data:
                output = model([query], [product["target"]])
                score = torch.softmax(output, dim=1)[0][1].item()  # マッチスコア
                scores.append((score, product["target"], product["product_id"]))

            # スコアでソート
            scores.sort(reverse=True)

            # Top 10でヒットを確認
            hit_position = None
            for pos, (score, name, pid) in enumerate(scores[:10], 1):
                if pid == correct_product_code:
                    hit_position = pos
                    if hit_position <= 10:  # Top 10にヒットした場合
                        hits += 1
                        reciprocal_ranks.append(1.0 / hit_position)  # MRR計算用
                    break

            # ヒットしなかった場合はMRRに0を追加
            if not hit_position:
                reciprocal_ranks.append(0.0)

            print(f"Query {idx}: '{query}' -> ", end='')
            if hit_position:
                print(f"Hit at position {hit_position}")
            else:
                print("Not found in top 10")

    # Hit@10スコア計算
    hit_rate = hits / sample_size
    # MRRスコア計算
    mrr = sum(reciprocal_ranks) / sample_size

    print(f"\nHit@10 Score: {hit_rate:.2f} ({hits}/{sample_size} queries found)")
    print(f"MRR Score: {mrr:.3f}")

    # 詳細な結果を表示
    print("\n詳細:")
    print(f"各クエリの逆順位: {[f'{rr:.3f}' for rr in reciprocal_ranks]}")


# In[ ]:


# 学習の実行
print("学習を開始します...")
num_epochs = 5
for epoch in range(num_epochs):
    avg_loss = train()
    print(f"Epoch {epoch+1}/{num_epochs}, Average Loss: {avg_loss:.4f}")


# In[ ]:


# モデルの保存
torch.save(model.state_dict(), './product_matcher-ja.pth')
print("\nモデルを保存しました: ./product_matcher-ja.pth")

# 評価の実行
print("\n評価を開始します...")
evaluate()


# # lossを類似度に変更

# In[ ]:


import torch
import torch.nn as nn
from transformers import BertModel, BertTokenizer, AutoTokenizer, AutoModel
import pandas as pd
import random

class SimpleProductMatcher(nn.Module):
    def __init__(self):
        super().__init__()
        # self.encoder = BertModel.from_pretrained('bert-base-multilingual-cased')
        self.encoder = AutoModel.from_pretrained('cl-tohoku/bert-base-japanese-v2')

        self.classifier = nn.Linear(768, 2)# cl-tohoku/bert-base-japanese-v2 などの日本語モデルを使用

        # self.tokenizer = BertTokenizer.from_pretrained('bert-base-multilingual-cased')
        # tokenizerも日本語対応が必要
        self.tokenizer = AutoTokenizer.from_pretrained('cl-tohoku/bert-base-japanese-v2')



    def forward(self, input_text, target_text):
        # 入力と製品名を結合してBERTに入力
        combined = [f"{i} [SEP] {t}" for i, t in zip(input_text, target_text)]

        # トークン化
        encoded = self.tokenizer(
            combined,
            padding=True,
            truncation=True,
            max_length=128,
            return_tensors='pt'
        )

        # BERTの出力を取得
        outputs = self.encoder(
            input_ids=encoded['input_ids'],
            attention_mask=encoded['attention_mask']
        )

        # 分類
        return self.classifier(outputs.pooler_output)

def create_training_data(df):
    training_data = []
    for _, row in df.iterrows():
        training_data.append({
            "input": row["search"],
            "target": row["product_name"],
            "product_id": row["product_code"]
        })
    return training_data

def create_batches(data, labels, batch_size=32):
    # データをシャッフル
    indices = list(range(len(data)))
    random.shuffle(indices)

    # バッチを作成
    for i in range(0, len(data), batch_size):
        batch_indices = indices[i:i + batch_size]
        batch_data = [data[idx] for idx in batch_indices]
        batch_labels = [labels[idx] for idx in batch_indices]

        input_texts = [d[0] for d in batch_data]
        target_texts = [d[1] for d in batch_data]

        yield {
            'input_texts': input_texts,
            'target_texts': target_texts,
            'labels': torch.tensor(batch_labels)
        }

def random_different_product(row, all_products):
    while True:
        random_product = random.choice(all_products)
        if random_product["product_id"] != row["product_id"]:
            return random_product["target"]


# In[ ]:


import torch
import torch.nn as nn
import torch.optim as optim
import pandas as pd
from sklearn.metrics import accuracy_score
import random

# 乱数シードを固定
random.seed(42)
torch.manual_seed(42)

# データの読み込み
df = pd.read_csv(DATA_CSV)
training_data = create_training_data(df)

# モデルとオプティマイザの初期化
model = SimpleProductMatcher()
optimizer = optim.Adam(model.parameters(), lr=2e-5)
criterion = nn.CrossEntropyLoss()

def train():
    model.train()

    # 正例の作成
    positives = [(row["input"], row["target"]) for row in training_data]

    # 負例の作成
    negatives = [(row["input"], random_different_product(row, training_data))
                for row in training_data]

    # 訓練データの準備
    train_data = positives + negatives
    train_labels = [1] * len(positives) + [0] * len(negatives)

    total_loss = 0
    total_batches = 0

    # 学習ループ
    for batch in create_batches(train_data, train_labels):
        optimizer.zero_grad()

        outputs = model(batch['input_texts'], batch['target_texts'])
        loss = criterion(outputs, batch['labels'])

        loss.backward()
        optimizer.step()

        total_loss += loss.item()
        total_batches += 1

    return total_loss / total_batches



# In[ ]:


def evaluate():
    model.eval()

    # evaluate_search_ja.pyと同じテストケースを使用
    sample_size = 10
    test_cases = df.sample(n=sample_size, random_state=42)

    hits = 0  # ヒット数をカウント
    reciprocal_ranks = []  # MRR計算用の逆順位を保存
    results = []  # 各クエリの結果を保存

    print("\nテスト結果:")
    with torch.no_grad():
        for idx, case in enumerate(test_cases.iterrows(), 1):
            _, row = case
            query = row["search"]
            correct_product_code = row["product_code"]

            # 全製品に対してスコアを計算
            scores = []
            for product in training_data:
                output = model([query], [product["target"]])
                score = torch.softmax(output, dim=1)[0][1].item()  # マッチスコア
                scores.append((score, product["target"], product["product_id"]))

            # スコアでソート
            scores.sort(reverse=True)

            # Top 10でヒットを確認
            hit_position = None
            for pos, (score, name, pid) in enumerate(scores[:10], 1):
                if pid == correct_product_code:
                    hit_position = pos
                    if hit_position <= 10:  # Top 10にヒットした場合
                        hits += 1
                        reciprocal_ranks.append(1.0 / hit_position)  # MRR計算用
                    break

            # ヒットしなかった場合はMRRに0を追加
            if not hit_position:
                reciprocal_ranks.append(0.0)

            print(f"Query {idx}: '{query}' -> ", end='')
            if hit_position:
                print(f"Hit at position {hit_position}")
            else:
                print("Not found in top 10")

    # Hit@10スコア計算
    hit_rate = hits / sample_size
    # MRRスコア計算
    mrr = sum(reciprocal_ranks) / sample_size

    print(f"\nHit@10 Score: {hit_rate:.2f} ({hits}/{sample_size} queries found)")
    print(f"MRR Score: {mrr:.3f}")

    # 詳細な結果を表示
    print("\n詳細:")
    print(f"各クエリの逆順位: {[f'{rr:.3f}' for rr in reciprocal_ranks]}")


# In[ ]:


# 学習の実行
print("学習を開始します...")
num_epochs = 5
for epoch in range(num_epochs):
    avg_loss = train()
    print(f"Epoch {epoch+1}/{num_epochs}, Average Loss: {avg_loss:.4f}")


# In[ ]:


# モデルの保存
torch.save(model.state_dict(), './product_matcher-ja-loss.pth')
print("\nモデルを保存しました: ./product_matcher-ja-loss.pth")

# 評価の実行
print("\n評価を開始します...")
evaluate()

