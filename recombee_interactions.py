import argparse
import csv
import os
import random
from datetime import datetime, timedelta, timezone

import pandas as pd
from recombee_api_client.api_client import RecombeeClient, Region
from recombee_api_client.api_requests import AddDetailView, Batch, RecommendItemsToUser
from recombee_api_client.exceptions import APIException

# Configurare credentiale Recombee
DB_NAME = os.getenv('RECOMBEE_DB', 'numele_bazei_tale_de_date')
PRIVATE_TOKEN = os.getenv('RECOMBEE_TOKEN', 'tokenul_tau_privat')
REGION = os.getenv('RECOMBEE_REGION', 'eu-west')

# Configurare dataset CSV (pentru a extrage ID-uri valide de item-uri)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PATH_DATASET = os.path.join(BASE_DIR, 'books.csv')
PATH_INTERACTIUNI = os.path.join(BASE_DIR, 'interactions.csv')
COLOANA_ID = 'book_id'  # Aceeasi coloana ID folosita la Lab 03

# Configurare generator utilizatori si interactiuni
NUMAR_UTILIZATORI = 20
VIZUALIZARI_PER_USER = (7, 11)
PROCENT_AUTORI_PREFERATI = 0.7
DEMO_USER_ID = 'demo_user'
DEMO_AUTOR = 'J.K. Rowling'
RANDOM_SEED = 42
BATCH_SIZE = 100
TIMESTAMP_START = datetime(2026, 11, 1, tzinfo=timezone.utc)

PROPRIETATI_AFISATE = ['title', 'authors', 'publication_year', 'average_rating']


def get_client():
    return RecombeeClient(DB_NAME, PRIVATE_TOKEN, region=Region[REGION.upper().replace('-', '_')])


def load_books():
    """Citeste ID-urile valide ale item-urilor din CSV-ul folosit la Lab 03."""
    df = pd.read_csv(PATH_DATASET)
    df[COLOANA_ID] = df[COLOANA_ID].astype(str).str.strip()
    df = df[df[COLOANA_ID] != ''].drop_duplicates(COLOANA_ID)
    df['autor_principal'] = df['authors'].str.split(',').str[0].str.strip()
    print(f"S-au incarcat {len(df)} item_id-uri unice din '{os.path.basename(PATH_DATASET)}'.")
    return df


def generate_interactions(df):
    """
    Genereaza o lista de tupluri (user_id, item_id) pentru AddDetailView.
    Include utilizatori sintetici + un utilizator demonstrativ cu cateva vizualizari initiale.
    """
    rng = random.Random(RANDOM_SEED)

    carti_per_autor = df.groupby('autor_principal')[COLOANA_ID].apply(list)
    autori_eligibili = sorted(a for a, carti in carti_per_autor.items()
                              if len(carti) >= 4 and a != DEMO_AUTOR)
    toate_cartile = df[COLOANA_ID].tolist()
    ponderi = df['ratings_count'].clip(lower=1).tolist()

    users = [f"user_{i:03d}" for i in range(1, NUMAR_UTILIZATORI + 1)]
    perechi = []
    profil = {}

    # Generare interactiuni aleatorii pe utilizatori si item-uri existente
    for user_id in users:
        autori = rng.sample(autori_eligibili, 2)
        if user_id in ('user_003', 'user_011', 'user_017'):
            autori[0] = DEMO_AUTOR
        profil[user_id] = autori

        vazute = set()
        n = rng.randint(*VIZUALIZARI_PER_USER)
        incercari = 0
        while len(vazute) < n and incercari < 200:
            incercari += 1
            if rng.random() < PROCENT_AUTORI_PREFERATI:
                item_id = rng.choice(carti_per_autor[rng.choice(autori)])
            else:
                item_id = rng.choices(toate_cartile, weights=ponderi, k=1)[0]
            vazute.add(item_id)
        perechi.extend((user_id, item_id) for item_id in sorted(vazute, key=int))

    # Cateva vizualizari initiale pentru utilizatorul demonstrativ
    rowling = df[df['autor_principal'] == DEMO_AUTOR].sort_values('publication_year')
    volume = rowling['title'].str.contains(r'Harry Potter, #\d\)', regex=True)
    demo_items = rowling[volume][COLOANA_ID].head(3).tolist()
    perechi.extend((DEMO_USER_ID, item_id) for item_id in demo_items)
    profil[DEMO_USER_ID] = [DEMO_AUTOR]

    catalog = set(toate_cartile)
    invalide = [p for p in perechi if p[1] not in catalog]
    if invalide:
        raise ValueError(f"Perechi cu item_id inexistent in catalog: {invalide[:5]}")

    interactiuni = [(u, i, TIMESTAMP_START + timedelta(minutes=7 * k))
                    for k, (u, i) in enumerate(perechi)]

    print(f"S-au generat {len(interactiuni)} interactiuni pentru "
          f"{len(profil)} utilizatori ({NUMAR_UTILIZATORI} + '{DEMO_USER_ID}').")
    return interactiuni, profil, demo_items


def save_interactions(interactiuni, df):
    titluri = dict(zip(df[COLOANA_ID], df['title']))
    with open(PATH_INTERACTIUNI, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['user_id', 'item_id', 'timestamp', 'title'])
        for user_id, item_id, ts in interactiuni:
            w.writerow([user_id, item_id, ts.isoformat(), titluri[item_id]])
    print(f"Perechile au fost salvate in '{os.path.basename(PATH_INTERACTIUNI)}'.")


def send_detail_views(client, interactiuni):
    """Trimite interactiunile AddDetailView catre Recombee in loturi (Batch) de cate 100."""
    print(f"\nSe trimit {len(interactiuni)} interactiuni AddDetailView in Recombee...")
    ok = duplicate = erori = 0

    for start in range(0, len(interactiuni), BATCH_SIZE):
        lot = interactiuni[start:start + BATCH_SIZE]
        # cascade_create=True creeaza automat utilizatorul daca nu exista deja
        requests = [AddDetailView(u, i, timestamp=ts, cascade_create=True) for u, i, ts in lot]
        responses = client.send(Batch(requests))

        for (u, i, _), r in zip(lot, responses):
            if r['code'] in (200, 201):
                ok += 1
            elif r['code'] == 409:
                duplicate += 1
            else:
                erori += 1
                print(f"  Eroare {r['code']} pentru ({u}, {i}): {r.get('json')}")
        print(f"S-a trimis un lot de {len(lot)} interactiuni... "
              f"({start + len(lot)}/{len(interactiuni)})")

    print(f"Rezultat: {ok} adaugate, {duplicate} existau deja, {erori} erori.")


def get_recommendations_for_user(client, user_id, count=5, scenario=None):
    """Apeleaza RecommendItemsToUser pentru un utilizator si afiseaza rezultatele."""
    print(f"\nSe cer {count} recomandari pentru utilizatorul '{user_id}'...")
    params = {
        "user_id": user_id,
        "count": count,
        "cascade_create": True,
        "return_properties": True,
        "included_properties": PROPRIETATI_AFISATE,
    }
    if scenario:
        params["scenario"] = scenario

    try:
        response = client.send(RecommendItemsToUser(**params))
    except APIException as e:
        print(f"Eroare API la obtinerea recomandarilor: {e}")
        return []

    recs = response.get("recomms", [])
    if not recs:
        print("Nu s-au returnat recomandari (verifica daca exista item-uri in baza).")
        return []

    print(f"Recomandari pentru '{user_id}' (recommId={response.get('recommId')}):")
    for idx, rec in enumerate(recs, start=1):
        v = rec.get("values", {})
        print(f"  {idx}. [{rec['id']}] {v.get('title')} - {v.get('authors')} "
              f"({v.get('publication_year')}, rating {v.get('average_rating')})")
    return recs


def main():
    parser = argparse.ArgumentParser(description="Lab 06: AddDetailView + RecommendItemsToUser")
    parser.add_argument('--dry-run', action='store_true',
                        help="genereaza si salveaza interactiunile fara sa apeleze Recombee")
    parser.add_argument('--skip-send', action='store_true',
                        help="nu mai trimite interactiunile, doar cere recomandari")
    parser.add_argument('--count', type=int, default=5, help="numarul de recomandari")
    args = parser.parse_args()

    df = load_books()
    interactiuni, profil, demo_items = generate_interactions(df)
    save_interactions(interactiuni, df)

    titluri = dict(zip(df[COLOANA_ID], df['title']))
    print(f"\n'{DEMO_USER_ID}' a vizualizat:")
    for item_id in demo_items:
        print(f"  - [{item_id}] {titluri[item_id]}")
    print(f"'user_001' prefera: {', '.join(profil['user_001'])}")

    if args.dry_run:
        print("\n--dry-run: nu s-a trimis nimic catre Recombee.")
        return

    client = get_client()
    if not args.skip_send:
        send_detail_views(client, interactiuni)

    # Testati recomandarile pentru utilizatorul demonstrativ (sau alt user_id)
    get_recommendations_for_user(client, DEMO_USER_ID, count=args.count)
    get_recommendations_for_user(client, 'user_001', count=args.count)


if __name__ == "__main__":
    main()
