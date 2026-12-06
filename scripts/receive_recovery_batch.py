"""Run with python -m scripts.receive_recovery_batch; never trigger import."""
import argparse
import json
from app.services.recovery_batch_receive import publish_batch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inbox', required=True)
    parser.add_argument('--published', required=True)
    parser.add_argument('--batch-id', required=True)
    parser.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    print(json.dumps(publish_batch(inbox=args.inbox, published=args.published,
                                   batch_id=args.batch_id, manifest_sha256=args.manifest_sha256)))


if __name__ == '__main__':
    main()
