"""Single-consumer local RabbitMQ demo. Install pika or run through Compose."""
import argparse
import os
import time
from contextlib import closing
from functools import partial

import pika

from review import connect, encode, fixtures, handle, screen

QUEUE = "bankflow.screen"
DEAD = "bankflow.rejected"


def channel_for(conn):
    ch = conn.channel()
    ch.queue_declare(queue=DEAD, durable=True)
    ch.queue_declare(queue=QUEUE, durable=True, arguments={
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": DEAD})
    ch.basic_qos(prefetch_count=1)
    return ch


def publish(ch, smoke):
    ch.confirm_delivery()
    events = fixtures()
    if smoke:
        events += [events[0], {"invalid": True}]
    for e in events:
        ch.basic_publish(exchange="", routing_key=QUEUE, mandatory=True,
                         body=encode(e).encode(), properties=pika.BasicProperties(
                             content_type="application/json", delivery_mode=2))


def smoke_test(ch):
    """Use a fresh, private broker. Exercise the real routing and ack path."""
    for name in (QUEUE, DEAD):
        info = ch.queue_declare(queue=name, passive=True).method
        if info.message_count or info.consumer_count:
            raise RuntimeError("Smoke test requires unused queues")
    publish(ch, True)
    with closing(connect(":memory:")) as db:
        for _ in range(len(fixtures()) + 2):
            method, props, body = ch.basic_get(queue=QUEUE, auto_ack=False)
            if method is None:
                raise RuntimeError("Missing message")
            handle(db, ch, method, props, body)
        stored = dict(db.execute("SELECT id,result FROM cases"))
        if stored != {e["id"]: encode(screen(e)) for e in fixtures()}:
            raise RuntimeError("Different stored outcomes")
    for _ in range(50):
        method, _, body = ch.basic_get(queue=DEAD, auto_ack=False)
        if method:
            if body != b'{"invalid":true}':
                raise RuntimeError("Unexpected rejected message")
            ch.basic_ack(delivery_tag=method.delivery_tag)
            print("Smoke test passed. Six cases, one replay and one rejected message.")
            return
        time.sleep(.1)
    raise RuntimeError("No dead letter received")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("worker", "publish", "smoke"))
    action = parser.parse_args().action
    credentials = pika.PlainCredentials("review", os.environ["LAB_PASSWORD"])
    parameters = pika.ConnectionParameters(host="rabbit", credentials=credentials,
                                            connection_attempts=10, retry_delay=2,
                                            blocked_connection_timeout=30)
    with closing(pika.BlockingConnection(parameters)) as connection:
        ch = channel_for(connection)
        if action == "publish":
            publish(ch, False)
        elif action == "smoke":
            smoke_test(ch)
        else:
            with closing(connect("/data/review.db")) as db:
                ch.basic_consume(queue=QUEUE, on_message_callback=partial(handle, db), auto_ack=False)
                ch.start_consuming()


if __name__ == "__main__":
    main()
