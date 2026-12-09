# LLM Connect – veřejný kurátorovaný katalog modelů

Veřejný zdroj dat pro aplikaci **LLM Connect** (LLM Model Advisor &
Capability Inspector). Repozitář obsahuje ručně udržovaný katalog LLM modelů
včetně nových i vyřazených modelů, informací o cenách, úrovni předplatného
a způsobu použití přes API klíče.

Aplikace si katalog stahuje z tohoto repozitáře (`dist/catalog.v1.json`),
ověřuje jeho integritu (SHA-256) a při jakémkoli problému použije vestavěný
katalog. Díky tomu může katalog růst a opravovat se bez nové verze aplikace.

## Struktura repozitáře

```text
.
├── README.md                      # tento soubor: struktura a pravidla katalogu
├── src/
│   └── curated.json               # editovatelný zdroj katalogu (sem se zapisuje)
├── dist/
│   ├── catalog.v1.json            # generovaný katalog pro aplikaci (needitovat ručně)
│   ├── catalog.v1.json.gz         # stejný katalog komprimovaný gzip
│   └── catalog.v1.json.gz.sha256  # SHA-256 kontrolní součet .gz souboru
├── schema/
│   └── catalog.schema.json        # JSON Schema pro src/curated.json (validace v editorech)
├── scripts/
│   └── build_catalog.py           # sestavení dist/ ze src/ (pouze standardní knihovna Pythonu)
└── .github/workflows/
    └── validate.yml               # CI: dist/ musí odpovídat src/
```

Editovatelný je vždy soubor `src/curated.json`. Soubory v `dist/` se
generují skriptem a commitují se společně se zdrojem.

## Formát katalogu

Soubor `dist/catalog.v1.json` má tento tvar:

```json
{
  "meta": {
    "generatedAtEpochMs": 1796774400000,
    "versionTag": "catalog.v1",
    "sha256JsonGz": "<sha256 souboru catalog.v1.json.gz>",
    "sha256Sqlite": null
  },
  "demo": false,
  "sourceNote": "zdroj: veřejný kurátorovaný katalog llm-connect-catalog",
  "models": [ { "model": { "...": "..." }, "capabilities": {}, "pricing": {}, "officialScores": {} } ]
}
```

Každý model má čtyři části:

### `model` – identita a popis

| Pole | Význam |
|---|---|
| `id` | stabilní strojový identifikátor, např. `muse-ember-1.1` |
| `canonicalName` | zobrazované jméno modelu |
| `provider` | poskytovatel, např. `Meta`, `Google`, `Anthropic` |
| `family` | řada modelu, např. `Gemini 4`, `Muse` |
| `releaseDate` | datum vydání (`YYYY-MM-DD`), neznámé → `null` |
| `knowledgeCutoff` | hranice znalostí (`YYYY-MM`), neznámá → `null` |
| `contextWindowTokens`, `maxOutputTokens` | velikost kontextu a max. výstupní tokeny |
| `architectureType` | `DENSE` nebo `MOE` |
| `parameterCountB` | parametry v miliardách, neznámé → `null` |
| `isOpenWeights` | otevřené váhy modelu |
| `zdrAvailable` | je nabízen režim bez uchování dat (ZDR) |
| `lifecycleStatus` | `ACTIVE` / `DEPRECATED` (vyřazený) / `UNAVAILABLE` (nedostupný) |
| `subscriptionTier` | úroveň předplatného nebo API tarifu, která model zpřístupňuje |
| `accessNote` | jak a proč lze model využívat; u vyřazených důvod a nástupce |
| `recommendedUse` | doporučené použití (krátce, používá se i pro hledání) |
| `strengths`, `limitations` | silné a slabé stránky |
| `tags` | štítky pro filtrování a hledání (např. `Kódování`, `Obrázky`, `Levný`) |
| `recommendedTemperature`, `recommendedTopP`, `recommendedRepetitionPenalty`, `recommendedMaxTokens` | doporučené parametry generování |

### `capabilities` – schopnosti

Booleovské příznaky: `vision`, `audioIn`, `toolUse` (function calling),
`jsonSchema` (strukturovaný výstup), `reasoningTokens` (režim uvažování),
`promptCaching`.

### `pricing` – cena a kanál

| Pole | Význam |
|---|---|
| `channel` | `API`, `LOCAL` nebo `WWW` (předplatný webový profil) |
| `inputPer1m`, `outputPer1m` | cena USD za 1M vstupních/výstupních tokenů |
| `cacheReadPer1m`, `cacheWritePer1m` | ceny cache tokenů |
| `wwwTierRequired`, `wwwMessageCap` | požadované předplatné a limit zpráv pro kanál WWW |

### `officialScores` – zveřejněné metriky

`arenaEloOverall`, `arenaEloCoding`, `arenaEloHard`, `arenaEloMath`,
`sweBenchVerified`, `liveCodeBench`, `gpqaDiamond`, `math500`, `ruler128k`,
`medianTps`, `medianTtftMs` a `sourceUpdatedAt` (zdroj a datum dat).

## Pravidla pro kurátory

- **Neověřenou hodnotu neuvádějte.** Neznámý údaj je `null`; aplikace pak
  zobrazí „—“. Nikdy nevymýšlejte benchmarky, ceny ani data vydání.
- **Uveďte zdroj.** U metrik a cen vyplňte `officialScores.sourceUpdatedAt`
  (např. `Google blog, 2026-10-13`), u data vydání/modelu zdroj do `accessNote`.
- **Vyřazený model neodstraňujte.** Nastavte `lifecycleStatus: "DEPRECATED"`
  (případně `"UNAVAILABLE"`), důvod a nástupce napište do `accessNote`.
  Vyřazené modely zůstávají v seznamu s odznakem, ale aplikace je nikdy
  nedoporučí jako dostupné.
- **Předplatné rozlišujte.** Do `subscriptionTier` napište konkrétní úroveň
  (např. `Google AI Pro a Ultra`, `placené API`, `bez předplatného (lokální)`).
- **Ceny jsou údaje k datu.** Změna ceny = změna zdroje v `sourceUpdatedAt`.

Příklad minimálního nového modelu:

```json
{
  "model": {
    "id": "priklad-model-1",
    "canonicalName": "Příklad Model 1",
    "provider": "Ukázkový",
    "family": "Příklady",
    "releaseDate": "2026-12-01",
    "contextWindowTokens": 128000,
    "architectureType": "DENSE",
    "lifecycleStatus": "ACTIVE",
    "subscriptionTier": "Placený API klíč",
    "accessNote": "Dostupný přes API poskytovatele (placený tarif).",
    "recommendedUse": "Obecné úlohy",
    "strengths": ["Dobrá čeština"],
    "limitations": ["Cloud latence"],
    "tags": ["Cloud API"]
  },
  "capabilities": { "toolUse": true, "jsonSchema": true },
  "pricing": { "channel": "API", "inputPer1m": 1.0, "outputPer1m": 4.0 },
  "officialScores": { "sourceUpdatedAt": "web poskytovatele, 2026-12-09" }
}
```

## Jak katalog upravit

1. Upravte `src/curated.json` (případně přes fork a pull request).
2. Sestavte distribuční soubory:

   ```bash
   python3 scripts/build_catalog.py
   cd dist && sha256sum -c catalog.v1.json.gz.sha256 && cd ..
   ```

3. Zkontrolujte vygenerované `dist/` a commitněte **zdroj i dist současně**.
   CI ověří, že `dist/` přesně odpovídá `src/curated.json`.

Aktualizace časového razítka: pole `generatedAt` v `src/curated.json`
udává datum této revize katalogu. Aplikace podle něj počítá stáří dat
a varuje při zastaralých údajích, proto ho při věcné změně aktualizujte.

## Jak katalog používá aplikace LLM Connect

- Aplikace stahuje `dist/catalog.v1.json` z tohoto repozitáře:
  `https://raw.githubusercontent.com/RaviSileb/llm-connect-catalog/main/dist/catalog.v1.json`
- Současně stáhne `catalog.v1.json.gz` a ověří SHA-256 proti
  `meta.sha256JsonGz` v katalogu. Při neshodě katalog odmítne.
- Při síťové chybě, neplatném JSONu nebo chybě v ověření použije
  vestavěný katalog aplikace (fallback). Aplikace tedy funguje i offline.
- Android aplikace navíc denně ověřuje dostupnost katalogu na pozadí
  (WorkManager). Běžné spuštění se vždy snaží načíst nejnovější veřejný
  katalog a teprve při selhání sáhne po vestavěném.

## Aktuální obsah

Katalog obsahuje 13 modelů: aktivní modely
(`meta-llama-3.1-70b-instruct`, `claude-3.5-sonnet`, `gpt-4o`, `deepseek-v3`,
`mistral-large-2`, `phi-3.5-mini-instruct`, `muse-ember-1.1`,
`gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon`,
`gemini-nano-banana-3`) a vyřazené modely s důvodem
(`muse-ember` → nahrazen verzí 1.1, `gemini-4-argon` → odebrán z aplikace
a nahrazen modely Neon, Hydrogen a Carbon).

## Rozsah a odpovědnost

Katalog je kurátorovaný ručně a odráží veřejně dostupné údaje poskytovatelů
k uvedeným datům. Ceny, benchmarky a dostupnost v předplatných se mohou
měnit; u každého modelu je uveden zdroj a datum (`sourceUpdatedAt`),
podle kterého lze aktuálnost posoudit. Aplikace katalog používá pro
rozhodování o vhodném modelu, ale nenahrazuje smluvní podmínky
jednotlivých poskytovatelů.


