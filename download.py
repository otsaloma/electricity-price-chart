#!/usr/bin/env python3

import boto3
import dataiter as di
import numpy as np
import os
import pandas as pd
import requests
import sys

from entsoe import EntsoePandasClient

def download():
    client = EntsoePandasClient(api_key=os.environ["ENTSOE_API_KEY"])
    now = pd.Timestamp.now("Europe/Helsinki")
    start = (now - pd.Timedelta(7, "D")).floor("D")
    end = (now + pd.Timedelta(2, "D")).floor("D")
    ts = client.query_day_ahead_prices("FI", start=start, end=end)
    data = di.DataFrame(datetime=ts.index.tz_localize(None).to_pydatetime())
    data.datetime = data.datetime.as_datetime()
    data.date = data.datetime.dt.to_string("%Y-%m-%d")
    data.time = data.datetime.dt.to_string("%H:%M")
    data.hour = data.datetime.dt.hour()
    data.price = ts.to_numpy() / 10 # EUR/MWh to snt/kWh
    data = data.group_by(
        "date",
        "hour",
    ).aggregate(
        datetime=di.first("datetime"),
        time=di.first("time"),
        price=di.mean("price"),
        price_min=di.min("price"),
        price_max=di.max("price"),
    )
    data.vat = 0.255
    data.price_with_vat = np.where(data.price > 0, data.price + data.vat * data.price, data.price)
    # Remove excess hour at the end of data.
    if data.time[-1] == "00:00":
        data = data.slice_off([data.nrow - 1])
    data.price = data.price.round(3)
    data.price_min = data.price_min.round(3)
    data.price_max = data.price_max.round(3)
    data.price_with_vat = data.price_with_vat.round(3)
    return data

def download_bucket():
    s3 = boto3.client("s3")
    response = s3.get_object(Bucket="otsaloma.io", Key="sahko/prices.json")
    data = di.DataFrame.from_json(response["Body"].read().decode("utf-8"))
    tomorrow = di.dt.today() + np.timedelta64(1, "D")
    if data.date.max() >= str(tomorrow):
        print("Bucket already has tomorrow's prices, skipping download.")
        return
    data = download()
    s3.put_object(
        Bucket="otsaloma.io",
        Key="sahko/prices.json",
        Body=data.to_json().encode("utf-8"),
        ACL="public-read",
        CacheControl="public, max-age=300")
    print(f"Wrote {data.nrow} prices to s3://otsaloma.io/sahko/prices.json.")

def download_local():
    data = download()
    data.write_npz("prices.npz")
    data.write_json("prices.json")
    print(f"From: {data.date.min()}")
    print(f"  To: {data.date.max()}")
    print(f"Wrote {data.nrow} prices to prices.npz.")
    print(f"Wrote {data.nrow} prices to prices.json.")

def lambda_handler(event, context):
    download_bucket()
    if url := os.getenv("SUCCESS_PING_URL"):
        requests.get(url, timeout=10)

if __name__ == "__main__" and sys.argv[1:]:
    if sys.argv[1] == "bucket":
        download_bucket()
    if sys.argv[1] == "local":
        download_local()
