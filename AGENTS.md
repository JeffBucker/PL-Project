# Instructions permanentes — PL-Project

## Périmètre

PL-Project développe un modèle quantitatif et interprétable d'optimisation
Fantasy Premier League. Le dépôt doit rester consacré au projet et ne doit
pas contenir de données personnelles, de secrets ou de jetons d'accès.

## Règles méthodologiques

- Préserver les IDs FPL comme identifiants de référence.
- Ne jamais transformer implicitement une donnée inconnue, invalide ou
  indisponible en zéro.
- Distinguer les constats mesurés, les hypothèses et les recommandations.
- Ne pas modifier les pondérations, contraintes ou fonctions objectif sans
  expliquer les conséquences et comparer à une baseline.
- Pour tout backtest, empêcher les fuites d'information temporelles et
  documenter la date de disponibilité de chaque variable.
- Vérifier le statut du solveur et les contraintes satisfaites avant
  d'exploiter une sélection.
- Préserver et contrôler les diagnostics de couverture et de provenance.

## Workflow de changement

- Les notebooks servent à l'exploration et à la restitution; les fonctions
  partagées et les tests doivent rester reproductibles hors réseau.
- Ne pas régénérer ou remplacer les Parquet versionnés sans l'indiquer
  explicitement.
- Ne pas pousser de changement GitHub sans autorisation explicite.
- Avant une modification de code, inspecter l'état Git et préserver les
  changements locaux existants.
- Après un changement, exécuter les tests pertinents et documenter les
  limitations de validation.

## Priorité courante

La première étape est l'audit quantitatif de la fonction objectif actuelle de
`optim2.ipynb` sur les données locales, sans modifier les pondérations ni le
code de production. Le contexte méthodologique détaillé est conservé dans
`docs/FPL_MODEL_CONTEXT.md`.
