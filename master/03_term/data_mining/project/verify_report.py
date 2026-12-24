"""Reproduce the Poetry sample and check the reported PolyAnalyst summaries.

Python 3.9+, standard library only. The pivot, F statistics and cluster sizes
below are recorded results of one run, not predictions on a new dataset.
"""
import argparse
import csv
import gzip
import json
from collections import Counter
from math import copysign, sqrt
from statistics import mean

# Sentiment Count by Rating: stars 1–5, columns Positive, Neutral, Negative.
PIVOT = ((237, 351, 486), (1564, 980, 1040), (6728, 2438, 2316),
         (13585, 3963, 3394), (16502, 4167, 3322))
FIELDS = ("user_id", "book_id", "rating", "review_text", "date_added", "n_votes")


def prepare(archive, output):
    seen_ids, pairs = set(), set()
    eligible, excluded = [], Counter()
    with gzip.open(archive, "rt", encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            key = row["user_id"], row["book_id"]
            if not all(key) or not row["review_id"]:
                raise ValueError("Missing identifier")
            if row["review_id"] in seen_ids or key in pairs:
                raise ValueError("Unexpected duplicate review or user/book pair")
            seen_ids.add(row["review_id"])
            pairs.add(key)
            text = (row["review_text"] or "").strip()
            if row["rating"] not in range(1, 6):
                excluded["unrated"] += 1
            elif len(text) < 15:
                excluded["short" if text else "empty"] += 1
            else:
                eligible.append(row)
    counts = Counter(row["user_id"] for row in eligible)
    sample = [r for r in eligible if counts[r["user_id"]] >= 5]
    excluded["few_reviews"] = len(eligible) - len(sample)
    ratings = Counter(r["rating"] for r in sample)
    print("Source rows:", len(seen_ids), "Excluded:", dict(excluded))
    print("Sample:", len(sample), "readers:", sum(v >= 5 for v in counts.values()),
          "books:", len({r["book_id"] for r in sample}))
    print("Ratings:", sorted(ratings.items()), "mean:", mean(ratings.elements()),
          "share 4–5:", (ratings[4] + ratings[5]) / len(sample))
    print("Repeated author/text rows beyond first:",
          len(sample) - len({(r["user_id"], r["review_text"]) for r in sample}))
    if output:
        with open(output, "x", newline="", encoding="utf-8") as dest:
            writer = csv.DictWriter(dest, fieldnames=FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(sample)


def check_summaries():
    rows = list(map(sum, PIVOT))
    columns = list(zip(*PIVOT))
    totals = list(map(sum, columns))
    n = sum(rows)
    print("Recorded run: English:", n, "excluded:", 84747 - n,
          "unknown:", 19360, "other:", 84747 - n - 19360)
    print("Sentiment totals:", totals)
    for i, row in enumerate(PIVOT, 1):
        print(i, "percent:", [round(100 * v / sum(row), 2) for v in row],
              "non-neutral:", round(100 * (1 - row[1] / sum(row)), 2))
    chi2 = 0
    for row in PIVOT:
        for value, total in zip(row, totals):
            expected = sum(row) * total / n
            chi2 += (value - expected) ** 2 / expected
    print("Chi-squared:", chi2, "Cramer V:", sqrt(chi2 / (2 * n)))
    for groups in ([rows], columns):
        sse = 0
        for group in groups:
            avg = sum(i * v for i, v in enumerate(group, 1)) / sum(group)
            print("Mean:", avg)
            sse += sum(v * (i - avg) ** 2 for i, v in enumerate(group, 1))
        print("Residual SD:", sqrt(sse / (n - 1)),
              "modal rating accuracy:", sum(map(max, groups)) / n)
    for critic, emotional, neither in [(25694, 31538, 19549), (18413, 18910, 31983)]:
        both = critic + emotional + neither - n
        print("Critic, Emotional, both, neither (%):",
              [round(100 * v / n, 2) for v in (critic, emotional, both, neither)])
    for delta, f in [(-0.13, 46.80), (0.04, 16.31)]:
        t = copysign(sqrt(f), delta)
        margin = 1.96 * delta / t
        print("Group 2 minus 1:", delta, "t:", t, "approximate 95% CI:",
              (delta - margin, delta + margin), "Cohen d:", t * sqrt(1/2342 + 1/1873),
              "R squared:", f / (f + 4213))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", help="goodreads_reviews_poetry.json.gz")
    parser.add_argument("--csv", help="create a new CSV for PolyAnalyst")
    args = parser.parse_args()
    if args.csv and not args.archive:
        parser.error("--csv requires the Poetry archive")
    if args.archive:
        prepare(args.archive, args.csv)
    check_summaries()
