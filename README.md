# PL-Project — Fantasy Premier League

Analyse des données FPL, enrichissement des historiques et sélection d'équipe avec PuLP.

## Installation

Python 3.12 recommandé (version testée). Dans un environnement virtuel :

```sh
python -m pip install -r requirements-notebook.txt
```

Les notebooks d'analyse et d'optimisation existants conservent leurs dépendances propres (notamment PuLP, requests et les bibliothèques de visualisation).

## Collecte et contrôle qualité

1. Ouvrir `data.ipynb` dans un nouveau kernel et exécuter les cellules dans l'ordre.
2. Contrôler les diagnostics et vérifier le succès de l'export solveur **avant** d'exécuter `optim1.ipynb` ou `optim2.ipynb`.
3. En cas d'erreur, inspecter `df_players_audit.parquet` et `df_players_excluded.csv`. Ne pas utiliser un ancien `df_players.parquet` par inadvertance.

Les cinq statistiques récentes sont calculées sur les N dernières lignes de `history` (y compris les matchs à zéro minute, et non sur N journées). Un zéro observé reste zéro; un champ inconnu, invalide ou indisponible reste NaN. Un historique court complet utilise le nombre réel de matchs. L'historique vide est distingué d'une erreur API.

Les fonctions d'enrichissement renvoient une copie avec les labels, l'ordre et le nombre de lignes intacts. Elles acceptent une colonne `id` ou un index nommé `id`. Le notebook valide l'unicité des IDs à l'export.

### Fichiers produits

| Fichier | Contenu |
|---|---|
| `df_players_audit.parquet` | Univers complet, NaN, statuts et provenance |
| `df_transfers_recent.parquet` | Agrégats récents distincts des transferts cumulés |
| `df_players_excluded.csv` | Motifs des exclusions potentielles |
| `df_players.parquet` | Entrée compatible avec les notebooks d'optimisation |
| `df_positions.parquet`, `df_teams.parquet` | Référentiels historiques |

Par défaut, `allow_incomplete_candidates = False` bloque l'export solveur si une donnée indispensable est manquante. Après contrôle de l'audit, passer explicitement à `True` permet d'exclure les joueurs incomplets; cela peut modifier l'univers ou la faisabilité. La fonction objectif et ses contraintes ne sont pas modifiées.

Le quotient points récents/xGI récent est indéfini si xGI est nul et reste NaN dans l'audit. Pour conserver la convention historique, la seule copie solveur utilise zéro si xGI est **réellement** nul et les points connus. Un xGI manquant n'est jamais assimilé à zéro.

## Mutualisation et cache

```python
import fonctions

with fonctions.FPLClient(season="2026-27", cache_dir=".fpl_cache") as client:
    histories = fonctions.fetch_histories(df_players, client)
    enriched = fonctions.enrich_players_with_last_n_matches_data(
        df_players, 4, snapshot=histories
    )
    transfers = fonctions.get_recent_transfers(
        df_players, 1, snapshot=histories
    )
```

Le snapshot déduplique par ID, y compris les erreurs, et permet des fenêtres différentes sans appels supplémentaires. Le notebook détermine automatiquement la saison à partir de la GW1. Bootstrap et fixtures sont relus à neuf.

Le cache local mémoire/disque persiste les historiques valides pendant 900 secondes par défaut, par saison et ID. Pas de réutilisation automatique des données expirées ni de mise en cache des erreurs ou des historiques partiels. Pour forcer une actualisation, mettre `cache_ttl_seconds = 0`. Le client HTTPX réutilise les connexions, applique un timeout de 12 s par opération et tente au plus trois fois les erreurs transitoires. Un 429 persistant ou cinq échecs consécutifs interrompt la collecte. Les fichiers de cache et d'audit sont ignorés par Git.

Pour partager le cache entre notebooks, réutiliser le même chemin et la même saison. Les transferts récents sont aussi directement disponibles dans l'export de `data.ipynb`.

## Tests hors réseau

```sh
python -m pip install -r requirements-tests.txt
python -m unittest -v
```

20 tests reproduisent entre autres le bug d'index 27/54, les erreurs API, les valeurs nulles réelles, les données partielles, la mutualisation, le TTL et le blocage des exports incomplets. Les tests notebook simulent les entrées API et l'écriture Parquet. Ils ne lancent ni l'API FPL réelle ni le solveur PuLP; un premier run réel doit être contrôlé.

## Optimisation

Les notebooks `optim1.ipynb`, `optim2.ipynb`, `FT.ipynb` et leurs paramètres d'optimisation sont inchangés. Aucun Parquet historique n'est régénéré par le correctif lui-même.
