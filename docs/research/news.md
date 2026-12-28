# News and stock reports

Packages: `qlib_bist.news` (collection, analysis, storage), `qlib_bist.intelligence` (stock reports), `qlib_bist.notifications` (Telegram). User guides in Turkish: [news](../paper-trading/haberler.md), [Telegram](../paper-trading/telegram.md).

**News do not change any portfolio.** The engine, risk, models and strategies must not import these packages; a test checks it, and another compares portfolio histories with and without news.

## Flow

```text
source -> clean and check -> companies -> event, sentiment, relevance -> paper.db -> stock report, commands, messages
```

| Module | Task |
|---|---|
| `items.py` | One checked item, and the interface `NewsProvider` |
| `rss.py` | RSS and Atom feeds. The only network access of the package |
| `files.py` | CSV and JSON Lines from the user |
| `kap.py` | Interface for KAP and invented announcements. No connection |
| `companies.py` | Tickers and names. The longest name wins; a name shared by two companies counts for neither |
| `classify.py` | Rules for 12 event classes and sentiment |
| `store.py` | Copies, new wordings, and reading as of a moment |
| `service.py` | Asks the sources; doubles the pause after each failure, up to a day |

## Sources

| Source | State |
|---|---|
| TCMB press releases, official Atom feed | Implemented, off by default. [Terms](https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Bottom+Menu/Diger/Kullanim+Sartlari): publication with attribution allowed, commercial use needs permission. Read on 2026-12-28: 20 items |
| Other feeds | The user adds the address and quotes the publisher's permission |
| Files | The user states the source and the permission |
| KAP | `DATA_UNAVAILABLE`. MKK's terms and fields could not be read without an account, so none are assumed. Tested with invented announcements |

`kap.org.tr`, `borsaistanbul.com` and `mkk.com.tr` are refused as feeds, because their terms need written permission.

## Time

An item has `published_at` and `first_seen_at`. It may be used from the later of the two, `available_at`; the database refuses anything earlier. So a report for a past moment never shows what this computer learned later.

- A date without a time counts as the end of that day.
- Times in the future are refused. Times without a zone are Turkish.
- `first_decision` gives the first session whose evening decision may use an item. Orders from it are filled at the next open.
- A changed text is stored as a new row. Reports for earlier moments keep the old one.
- Consequence: files imported today cannot serve a back-test of last year. That would need a source whose publication times are trusted, and a decision written down before the test.

## Classification

Rules on normalised text. The result lists the words that decided it and has no confidence figure. Sentiment means the usual reading for shareholders, not an expected price move. Relevance (1 to 3) is a sorting rule.

### Measured quality

111 invented sentences about invented companies (`examples.py`): 56 for development, 55 for the test. The test part was written before the rules and measured once with `kurallar-1`.

| Test part, 55 sentences | Event class | Sentiment |
|---|---|---|
| Always the most frequent class | 11% | 36% |
| Letter sequences with logistic regression, trained on 56 sentences | 47% | 55% |
| **Rules** | **87%** (95% interval 76 to 94%) | **69%** (56 to 80%) |

On the development part the rules reach 100%, which only shows that they were written for it.

- The typical error is a good or bad item called neutral: recall is 47% for positive and 60% for negative items. Precision is 88% and 92%.
- Weakest classes: investment (1 of 4 found) and risk (2 of 4).
- **These figures do not describe real news.** One author wrote the sentences, the labels and the rules, and headlines are cleaner than real announcements. An independent set with labels from another person is missing.
- The logistic regression was run a second time with the library's default regularisation, because the first setting was deprecated (49% and 53% before). The rules were not changed after the test.

Changing the rules needs a new name in `RULES` and new test sentences.

## Language models

Metadata read on Hugging Face on 2026-12-28. Licences are what the uploader states. No model was downloaded or run, so **their quality on Turkish financial text is unknown**.

| Model | Licence | Size | Trained on | Verdict |
|---|---|---|---|---|
| `ayse-solmaz/turkish-sentiment-electra-small` | MIT | 55 MB | General text | Candidate, small enough for a CPU |
| `codealchemist01/turkish-sentiment-analysis` | Apache-2.0 | 443 MB | General text | Candidate |
| `kaixkhazaki/turkish-sentiment` | MIT | 443 MB | General text | Candidate |
| `msamilim/electra-turkish-sentiment-optuna-hpo` | Apache-2.0 | 443 MB | Product reviews | Candidate |
| `FurkanFatihCiftci/turkish_bert_stock_market_classification_sentiment` | MIT | 443 MB | Stock comments, source not named | Candidate; its stated 97% cannot be checked |
| `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` | MIT | 558 MB | Sentence pairs in more than 26 languages | Candidate without training |
| `savasy/bert-base-turkish-sentiment-cased` | **None stated** | 443 MB | Reviews and tweets | Not used |
| `cardiffnlp/twitter-xlm-roberta-base-sentiment` | None stated | 1.1 GB | Tweets, no Turkish fine-tuning; no safetensors | Not used |
| Turkish finance chat models (Llama, Qwen, Gemma) | Varies | 3 to 14 billion parameters | Not checked | Too large for the bot |

Data sets that were not used:

- `finansai/kap-turkish-financial-sentiment`, labelled MIT: texts come from KAP, whose terms need permission, and the labels were written by GPT-4.
- `aliemre2023/turkish-financial-sentiment-dataset`: translated sentences, no licence stated.

[Notebook 08](../../notebooks/colab/08_turkish_nlp_evaluation.ipynb) compares the six candidates on free Colab, which already has the libraries. It is off by default, pins every revision, loads safetensors only and refuses models with their own code. The model part has never been run. The local bot needs neither `torch` nor `transformers`; installing them needs approval.

## Stock report

`analyse_stock` returns a `StockReport`; `to_dict()` is the interface for the dashboard, and `schema` changes with the meaning of a field. Technical, fundamental, model, news, portfolio and data quality parts stay separate. There is no combined score.

| Result | When |
|---|---|
| `INSUFFICIENT_DATA` | No permitted prices, incomplete session, unexplained price jump, or fewer than 60 sessions |
| `NO_SIGNAL` | No running model, or the models disagree |
| `BUY`, `HOLD`, `SELL` | All running models give the same class. Shown with their status, so far always `UNVALIDATED` |

`BUY` means a top rank with a positive prediction, `SELL` the opposite; see [models](models.md). Price ratios are left out, because they need the change in share count since the balance sheet.

Structured output for other programs: `--json` on `haber-durum`, `haberler`, `duygu-raporu`, `sirket-analiz` and `bildirimler`.

## Notifications

One way only: the program reads no commands. `collect.py` turns records of the bot into messages, `outbox.py` stores and delivers them, `telegram.py` sends.

- Off by default. Switched on, it starts as a dry run; sending needs a second setting.
- Each message has a unique key, is marked before sending and is not repeated if the outcome is unclear. Emergency halts are repeated.
- At most 10 messages per run and 40 per day, at least 1.1 seconds apart. Halts ignore the daily limit. Telegram's `retry_after` is respected; five attempts; old messages expire.
- Only private chats listed in `.env`. The database stores a digest of the chat number.
- The scheduler runs news and notifications after its own jobs. Their errors become a line on the screen.
