"""Read-only qualification of an existing same-repository pull request."""
import argparse
import json

from ont.integrations.delivery import GitHubDelivery


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repository', 'head', 'base', 'commit', 'number'):
        parser.add_argument(name, type=int if name == 'number' else str)
    args = parser.parse_args()
    delivery = GitHubDelivery(args.repository, [args.repository])
    result = delivery.reconcile(args.head, args.base, expected_commit=args.commit)
    expected = f'https://github.com/{args.repository}/pull/{args.number}'
    if not result or result['url'] != expected:
        parser.error('Expected pull request not confirmed')
    print(json.dumps({**result, 'commit': args.commit}, sort_keys=True))


if __name__ == '__main__':
    main()
