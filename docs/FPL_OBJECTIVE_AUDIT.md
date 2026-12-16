# Audit quantitatif de la fonction objectif `optim2`

## Périmètre et données

Audit descriptif réalisé sur le `df_players.parquet` local au 16 décembre
2026 : 683 joueurs, index FPL conservé, 77 GKP, 223 DEF, 303 MID et 80 FWD.
Les douze facteurs de l'objectif ne présentent aucune valeur manquante dans
ce fichier solveur. Les résultats ci-dessous auditent la formule actuelle; ils
ne constituent pas encore un backtest de rendement futur.

Les sélections comparées sont celles enregistrées dans les sorties locales des
notebooks : `optim1` coûte 799 unités et `optim2` 1078 unités. Les deux
sélections respectent les quotas affichés dans les notebooks. L'intersection
est de 4 joueurs sur 15.

## 1. Constats mesurés

### Échelles des facteurs

| Facteur | Moyenne | Écart-type | Médiane | Min–max |
|---|---:|---:|---:|---:|
| `points_per_cost` | 0,378 | 0,420 | 0,233 | 0–1,787 |
| `ict_index` | 22,880 | 27,893 | 12,300 | 0–148,2 |
| `minutes_last` | 28,829 | 34,010 | 9,500 | 0–90 |
| `total_points_last` | 1,329 | 1,761 | 0,250 | −0,75–8,25 |
| `ict_last` | 1,556 | 2,161 | 0,375 | 0–12,425 |
| `goals_conceded_per_90` | 1,142 | 2,098 | 0,900 | 0–30 |
| `xGI_last` | 0,075 | 0,138 | 0,003 | 0–0,883 |
| `saves_per_90` | 0,112 | 0,589 | 0 | 0–4,9 |
| `clean_sheets_per_90` | 0,162 | 0,218 | 0 | 0–1,22 |
| `defensive_contribution_per_90` | 5,797 | 11,255 | 5,530 | 0–180 |
| `fdr_next_6` | 3,066 | 0,368 | 3,167 | 2,333–3,667 |
| `total_points_last_per_xGI_last` | 36,755 | 147,825 | 1,969 | 0–2600 |

La formule utilise les valeurs brutes. Les poids ne représentent donc pas une
importance relative : par exemple, `minutes_last` et `ict_index` ont des
échelles beaucoup plus larges que `xGI_last` ou `points_per_cost`.

### Contributions au score individuel

La part absolue de la dispersion des contributions est dominée par :

| Facteur | Contribution moyenne absolue | Part de la contribution absolue |
|---|---:|---:|
| `minutes_last` | 2,883 | 40,8 % |
| `ict_index` | 2,288 | 32,4 % |
| `fdr_next_6` | 0,920 | 13,0 % |
| `total_points_last` | 0,266 | 3,8 % |
| `ict_last` | 0,311 | 4,4 % |
| `defensive_contribution_per_90` | 0,218 | 3,1 % |
| autres facteurs réunis | 0,167 | 2,5 % |

`xGI_last`, `saves_per_90` et `clean_sheets_per_90` contribuent très peu à la
dispersion globale avec ces poids. Le ratio `total_points_last_per_xGI_last`
est sans effet, car son poids vaut exactement zéro.

### Analyse par poste

La moyenne du score brut est de 2,72 pour GKP, 5,65 pour DEF, 5,38 pour MID
et 4,46 pour FWD. Cette comparaison n'est pas une preuve de qualité
prédictive : elle reflète en partie les différences d'échelle et les facteurs
activés par poste.

Les contributions moyennes les plus visibles sont :

| Poste | `ict_index` | `minutes_last` | `fdr_next_6` | facteur spécifique notable |
|---|---:|---:|---:|---|
| GKP | 0,941 | 2,338 | −0,918 | `saves_per_90` +0,099 |
| DEF | 2,120 | 3,357 | −0,917 | défense −0,231, contribution défensive +0,667 |
| MID | 2,714 | 2,840 | −0,922 | `ict_last` +0,377, `xGI_last` +0,010 |
| FWD | 2,440 | 2,249 | −0,919 | `xGI_last` +0,014 |

Le même poids FDR produit une pénalité presque identique par joueur quel que
soit le poste. En revanche, `defensive_contribution_per_90` a une contribution
beaucoup plus forte chez les DEF; cela vient de l'échelle, pas d'une
calibration par poste.

## 2. Corrélations et redondance

Les corrélations brutes les plus importantes sur l'univers complet sont :

| Paire | Corrélation |
|---|---:|
| `ict_index` / `ict_last` | 0,87 |
| `total_points_last` / `ict_last` | 0,87 |
| `minutes_last` / `total_points_last` | 0,85 |
| `points_per_cost` / `minutes_last` | 0,84 |
| `points_per_cost` / `ict_index` | 0,83 |
| `ict_last` / `xGI_last` | 0,86 |

Pour MID/FWD, `ict_last`–`xGI_last` atteint 0,90 et
`total_points_last`–`ict_last` 0,90. Pour DEF/GKP, `points_per_cost`–`ict_index`
atteint 0,90 et `minutes_last`–`ict_last` 0,89.

La matrice complète doit être recalculée dans un artefact d'analyse
reproductible si les données changent. Ces valeurs suffisent toutefois à
établir un risque mesuré de double comptage : plusieurs variables décrivent
la même disponibilité/production offensive.

## 3. Comparaison `optim1` / `optim2`

| Métrique | `optim1` | `optim2` |
|---|---:|---:|
| Coût total (unités 0,1 M£) | 799 | 1078 |
| Minutes cumulées | 18 966 | 19 417 |
| Ownership cumulé | 219,4 | 406,8 |
| `points_per_cost` cumulé | 21,658 | 18,008 |
| Joueurs communs | — | 4/15 avec optim1 |

`optim2` paie donc 279 unités supplémentaires pour un score multicritère
différent, davantage de minutes cumulées et une ownership cumulée beaucoup plus
élevée, tout en sacrifiant l'agrégat `points_per_cost`. Cela décrit un
changement de préférence du modèle, pas une amélioration prédictive.

Les sorties montrent aussi que le budget de 1500 unités n'est pas saturé
(`optim2` utilise 1078). Si les prix sont bien en unités de 0,1 M£, cela
correspond à 107,8 M£; il faut confirmer si 150,0 M£ est volontaire ou si le
budget FPL cible devrait plutôt être 1000 unités.

## 4. Audit mathématique et technique

- La construction actuelle de l'objectif est linéaire : chaque terme est un
  coefficient joueur multiplié par une variable binaire.
- La sélection actuelle utilise `player_vars[i].varValue == 1` **après** la
  résolution. Le piège conceptuel `player_vars[i] == 1` avant résolution n'est
  donc pas présent dans le code local inspecté.
- Les quotas imposent exactement 15 joueurs et 2/5/5/3 par poste; la limite de
  3 joueurs par club et le budget sont appliqués.
- Le contrôle du statut du solveur est présent dans le notebook. Il reste à
  rendre ce contrôle explicitement reproductible dans l'environnement de test
  avec la version exacte de PuLP/HiGHS, car ces APIs peuvent retourner des
  objets de statut différents selon la version.
- Le `reset_index(drop=True)` de `optim2` est cohérent avec les accès par
  position dans le notebook, mais il supprime l'ID FPL de la table de travail.
  L'ID doit être restauré ou conservé explicitement dans tout résultat exporté.
- Le modèle sélectionne un effectif de 15; il ne modélise pas encore le XI,
  le banc, le capitaine, les remplacements ou les minutes attendues.

## 5. Sensibilité et recommandations

Une variation isolée de ±50 % d'un poids, sans renormalisation et en observant
le classement individuel sur les données actuelles, conserve une corrélation
de rang supérieure ou égale à 0,997 avec le score de base dans les tests
descriptifs. Cela indique surtout que les facteurs dominants par échelle
écrasent les petits facteurs; ce n'est pas une preuve de robustesse de la
sélection sous contraintes.

Recommandations, dans l'ordre :

1. Normaliser les facteurs par poste et définir à l'avance la méthode
   (z-score robuste, percentile ou winsorisation), puis comparer la sélection
   à la baseline `optim1`.
2. Tester une réduction de dimension ou une pénalisation de redondance pour
   `ict_index`, `ict_last`, minutes et points récents.
3. Fixer explicitement le budget et ses unités avant toute calibration.
4. Construire un backtest par Gameweek avec uniquement l'information
   disponible avant la deadline; mesurer points du XI, capitaine, banc,
   coût, transferts et stabilité.
5. Estimer les points futurs plutôt que d'optimiser directement des proxies
   rétrospectifs; calibrer les poids sur une période d'entraînement et les
   évaluer sur une période hors échantillon.
6. Contrôler la faisabilité et la couverture à chaque Gameweek, en conservant
   les exclusions imputables aux données manquantes.

## Limites

Cet audit est transversal et utilise un seul snapshot. Il ne mesure ni la
performance future, ni la stabilité temporelle, ni la valeur causale du FDR.
Les résultats de sélection proviennent des sorties locales enregistrées dans
les notebooks; l'audit ne relance pas le solveur tant que les dépendances
exactes de PuLP/HiGHS ne sont pas disponibles dans l'environnement courant.
