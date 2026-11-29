import json
import re
from html.parser import HTMLParser

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

extra_stop = {"tesco", "plc", "uk", "information", "return", "address", "stores",
              "ltd", "welwyn", "garden", "city", "hertfordshire", "product",
              "products", "contact", "customer", "services", "box", "freepost",
              "please", "use", "used", "using", "item", "items"}
stop_words = ENGLISH_STOP_WORDS.union(extra_stop)


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        self.text.append(data)


def remove_html(s):
    p = TextParser()
    p.feed(s or "")
    return re.sub(r"\s+", " ", " ".join(p.text)).strip()


def lemma(w):
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ches", "shes", "sses", "xes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def preprocess(text):
    text = re.sub(r"[^a-z\s]", " ", text.lower())
    words = [lemma(w) for w in text.split() if len(w) > 2 and w not in stop_words]
    return " ".join(w for w in words if w not in stop_words)


with open("tesco_sample.json", encoding="utf-8") as f:
    df = pd.DataFrame(json.load(f))

print("produse:", len(df))
df["text"] = df["description"].apply(remove_html)
df = df.drop_duplicates(subset="sku").drop_duplicates(subset="text")
df["processed"] = df["text"].apply(preprocess)
df = df[df["processed"] != ""].reset_index(drop=True)
print("produse unice:", len(df))

vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
tfidf = vectorizer.fit_transform(df["processed"])
print("tfidf:", tfidf.shape)

sim = cosine_similarity(tfidf)

a = tfidf[0].toarray()[0]
b = tfidf[1].toarray()[0]
manual = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
print("verificare:", round(sim[0, 1], 6), round(manual, 6))

import os
os.makedirs("output", exist_ok=True)
labels = [f"{i}: {n}" for i, n in enumerate(df["name"])]
pd.DataFrame(sim, index=labels, columns=labels).round(4).to_csv("output/similarity_matrix.csv")

i, j = np.triu_indices_from(sim, k=1)
pairs = pd.DataFrame({
    "product_1": df["name"].values[i],
    "product_2": df["name"].values[j],
    "score": sim[i, j],
}).sort_values("score", ascending=False)
pairs.head(50).round(4).to_csv("output/top_pairs.csv", index=False)

print("\ntop 10 perechi:")
for _, r in pairs.head(10).iterrows():
    print(f"{r.score:.3f}  {r.product_1}  <->  {r.product_2}")

q = df.index[df["name"] == "Bondi Sands Aero Self Tanning Foam 225Ml"][0]
print("\nsimilare cu", df.loc[q, "name"])
for k in np.argsort(-sim[q])[1:6]:
    print(f"{sim[q, k]:.3f}  {df.loc[k, 'name']}")
