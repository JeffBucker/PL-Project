# PL-Project — Contexte du modèle FPL et feuille de route

## Objectif

Développer un modèle quantitatif d'optimisation Fantasy Premier League,
inspiré de la gestion quantitative de portefeuille, afin de maximiser les
points futurs attendus sous les contraintes FPL. Le modèle doit être robuste,
interprétable et validé empiriquement; il ne doit pas se limiter à classer les
joueurs sur leurs points passés.

## Architecture

- `fonctions.py` : collecte, cache, enrichissement et contrôles de qualité.
- `data.ipynb` : préparation et export des données.
- `optim1.ipynb` : baseline fondée sur `points_per_cost`.
- `optim2.ipynb` : score multicritère linéaire.
- `FT.ipynb` : analyses d'effectif.
- `sandbox.ipynb` : explorations.
- `test_fonctions.py`, `test_notebook.py` : tests hors réseau.

## État déjà intégré

La refonte de la collecte intégrée dans `main` corrige l'alignement sur les
index pandas non consécutifs, sépare zéro réel et valeur manquante, gère les
erreurs et timeouts API, mutualise les appels `element-summary`, ajoute un
cache mémoire/disque TTL par saison, conserve les diagnostics de provenance et
bloque les exports solveur incomplets. Elle ne modifie pas la fonction objectif.

Le propriétaire a indiqué avoir exécuté `data.ipynb`, `optim1.ipynb` et
`optim2.ipynb` dans le Codespace. Les Parquet locaux peuvent donc être plus
récents que ceux versionnés sur GitHub.

## Conventions

- ID FPL comme identifiant de référence.
- Fenêtre historique récente par défaut : 4 dernières lignes de `history`.
- Calendrier prévisionnel par défaut : 6 prochains matchs.
- Historique partagé entre les enrichissements.
- Donnée manquante jamais assimilée automatiquement à zéro.
- Cache séparé par saison FPL.

## Modèles actuels

### `optim1`

Maximise la somme de `points_per_cost`, avec une pénalisation ownership
actuellement nulle (`alpha = 0`). Les variables sont binaires et les
contraintes imposent 15 joueurs, les quotas 2/5/5/3, au plus 3 joueurs par
club, un budget et un minimum de minutes cumulées. Le budget est codé à 1500
unités de 0,1 M£; sa cohérence avec le budget FPL visé doit être vérifiée.

### `optim2`

Score linéaire avec les pondérations actuellement codées dans le notebook :

| Facteur | Poids |
|---|---:|
| `points_per_cost` | +0,2 |
| `ict_index` | +0,1 |
| `minutes_last` | +0,1 |
| `total_points_last` | +0,2 |
| `ict_last` | +0,2 |
| `xGI_last` | +0,1, MID/FWD |
| `goals_conceded_per_90` | −0,2, GKP/DEF |
| `saves_per_90` | +0,1, GKP |
| `clean_sheets_per_90` | +0,1, GKP/DEF |
| `defensive_contribution_per_90` | +0,1, GKP/DEF |
| `fdr_next_6` | −0,3 |
| `total_points_last_per_xGI_last` | 0,0, MID/FWD |

Ces poids ne sont pas des contributions comparables tant que les facteurs ne
sont pas normalisés.

## Risques à examiner

Différences d'échelle, redondance/corrélation, biais de temps de jeu,
mélange de fenêtres saisonnières et récentes, confusion performance passée /
rendement futur, traitement par poste, ratio points/prix, linéarité du FDR,
sensibilité aux fenêtres, surapprentissage des poids, et sélection de
l'effectif sans modélisation explicite du XI, du banc et du capitaine.

## Feuille de route

1. Audit mathématique de la fonction objectif existante.
2. Normalisation et comparabilité des facteurs.
3. Corrélations et redondances.
4. Estimation des points futurs attendus.
5. Backtest historique sans fuite d'information.
6. Calibration empirique des pondérations.
7. Optimisation dynamique multi-Gameweeks avec transferts, budget, capitaine
   et chips.
8. Adaptation au classement et au besoin de différenciation.

## Première mission

Produire un audit quantitatif local de `optim2.ipynb` : distributions,
contributions pondérées, analyse par poste, corrélations brute et par poste,
facteurs dominants, sensibilité aux poids, comparaison avec `optim1`, contrôle
technique de l'optimisation et recommandations. Cette étape ne modifie ni les
pondérations ni le code de production. Le rapport courant est
`docs/FPL_OBJECTIVE_AUDIT.md`.

## Phase 2 — normalisation exploratoire

La phase suivante est portée par `audit_normalisation.ipynb`, un notebook
distinct qui ne modifie pas `optim1.ipynb` ni `optim2.ipynb`. Les six variantes
comparées conservent initialement les pondérations nominales : objectif brut,
min-max global, z-score global, z-score par poste, z-score robuste par poste et
rangs percentiles par poste.

### Convention de budget

Toutes les analyses de cette phase expriment le prix en unités de 0,1 M£ :
1000 unités = 100,0 M£. Les notebooks historiques contiennent `1500`, mais le
dépôt ne permet pas de démontrer que 1500 unités est le budget réellement
disponible pour la saison. Le notebook teste donc explicitement les scénarios
1000, 1200 et 1500; le scénario à retenir doit être confirmé à partir de la
règle de la saison ou de l'état de jeu.

### Définition de la dispersion absolue

Pour un facteur `j` et un joueur `i`, la contribution est
`c_ij = poids_j × facteur_normalisé_ij`, avec zéro pour un facteur inapplicable
au poste. La **dispersion absolue** d'un facteur est la somme
`D_j = Σ_i |c_ij|` sur l'univers de joueurs. Sa part est
`D_j / Σ_k D_k`. Le rapport initial présentait aussi la moyenne
`D_j / nombre_de_joueurs` sous le nom de contribution moyenne absolue. Cette
mesure décrit l'amplitude dans l'univers, pas une variance statistique et pas
une performance prédictive.

À partir de la phase 2, cette quantité est nommée **contribution absolue
cumulée** et non plus dispersion. Les mesures de dispersion ajoutées sont
l'écart-type et l'écart interquartile des contributions pondérées, ainsi que
l'écart absolu moyen à la médiane calculé dans chaque poste puis moyenné entre
postes. Le pouvoir de différenciation est mesuré par
`Cov(contribution_j, score_total) / Var(score_total)`. Le même ratio est
recalculé après soustraction, pour chaque facteur, de sa moyenne dans le poste;
le score total associé est alors la somme des contributions centrées.

### Résultats exécutés

Le notebook a été exécuté intégralement le 16 décembre 2026 dans un
environnement isolé Python 3.12.3 (`pandas 2.2.3`, `numpy 2.3.5`, `pyarrow
26.0.1`, `PuLP 4.3.1`, `highspy 1.16.1`). Le solveur disponible et utilisé est
HiGHS; les 18 combinaisons méthode-budget ont le statut `Optimal`, respectent
les 15 joueurs, les quotas par poste, le budget et la limite de trois joueurs
par club.

| Méthode | Budget | Coût sélectionné | Ownership | Score objectif |
|---|---:|---:|---:|---:|
| Original | 1000 | 995 | 337,5 | 306,1334 |
| Min-max | 1000 | 999 | 379,6 | 7,7460 |
| Z global | 1000 | 999 | 379,6 | 34,3497 |
| Z par poste | 1000 | 943 | 355,0 | 34,8857 |
| Z robuste par poste | 1000 | 994 | 349,9 | 162,1614 |
| Percentile par poste | 1000 | 947 | 294,1 | 11,7585 |
| Original | 1200 | 1078 | 406,8 | 311,0749 |
| Min-max | 1200 | 1028 | 396,1 | 7,8149 |
| Z global | 1200 | 1052 | 432,0 | 34,7530 |
| Z par poste | 1200 | 1052 | 432,0 | 35,3062 |
| Z robuste par poste | 1200 | 1051 | 390,8 | 162,7924 |
| Percentile par poste | 1200 | 1038 | 340,7 | 11,7585 |

À 1500, aucune sélection ne dépense davantage qu'à 1200 : le budget n'est
donc pas contraignant dans ce snapshot. Les résultats à 1500 sont identiques à
1200 pour l'original, le min-max, le z-score global et le z-score par poste.

Au budget de référence 1000, l'intersection avec l'original est de 7 joueurs
pour min-max, z-score global et z-score robuste, 6 pour z-score par poste et 4
pour percentiles. Le Jaccard min-max/z-score global vaut 1,00; il vaut 0,15
entre l'original et les percentiles. La normalisation change donc fortement la
sélection alors que les poids nominaux restent inchangés.

Pour le ratio `Cov(contribution, score_total) / Var(score_total)`, les facteurs
dominants sont :

| Variante | Dominants avant centrage | Dominants après centrage par poste |
|---|---|---|
| Original | minutes 0,4809; ICT 0,3831 | minutes 0,4836; ICT 0,3818 |
| Min-max | points/prix 0,1921; FDR 0,1903 | FDR 0,1915; points/prix 0,1912 |
| Z global | points récents 0,1922; ICT récent 0,1917 | points récents 0,1922; ICT récent 0,1903 |
| Z par poste | ICT récent 0,1942; points récents 0,1924 | identique à 4 décimales |
| Z robuste par poste | ICT récent 0,7672 | ICT récent 0,7341 |
| Percentiles par poste | points/prix 0,1950; points récents 0,1943 | points/prix 0,1967; points récents 0,1960 |

Le centrage par poste modifie peu l'original, le z-score global, le z-score par
poste et les percentiles. Il confirme que la domination de minutes/ICT dans la
version brute n'est pas seulement un effet de différence moyenne entre postes.
Le z-score robuste présente une concentration anormale sur `ict_last`; son
usage nécessiterait donc un diagnostic des valeurs extrêmes et du MAD par
poste avant toute sélection.

Les écarts-types, IQR, écarts absolus moyens à la médiane par poste et ratios
de covariance complets sont conservés dans les sorties exécutées de
`audit_normalisation.ipynb`. La mesure absolue cumulée y est présentée sous le
nom `sum_absolute_contribution` / `share_absolute_contribution`, jamais comme
une mesure de dispersion.

### Contrôle de l'objectif

L'inspection locale confirme l'absence du filtre symbolique
`if player_vars[i] == 1` dans la construction de l'objectif avant résolution.
Les variables binaires sont multipliées par les coefficients dans la somme;
la sélection est filtrée ensuite par `varValue == 1` après résolution.

## Règles de collaboration

Toute évolution doit expliquer ses conséquences, utiliser des tests
reproductibles, comparer les nouveaux modèles à une baseline, éviter les
fuites rétrospectives et mettre à jour ce contexte après validation.
