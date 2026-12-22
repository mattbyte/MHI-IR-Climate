# Contributing

Bug reports, IR captures from other remotes, and pull requests are welcome. Report bugs through [issues](https://github.com/mattbyte/MHI-IR-Climate/issues/new/choose).

## Making a change

1. Fork the repository and create a branch from `main`.
2. Run `scripts/setup` to install the development requirements. This needs Python 3.14. The included dev container runs it for you.
3. Make your change, and add or update tests in `tests/`.
4. Run `scripts/lint` and `scripts/test`.
5. Open a pull request.

`scripts/develop` starts Home Assistant on port 8123 with the integration available.

## Commit messages and releases

Commits on `main` follow [Conventional Commits](https://www.conventionalcommits.org/), because [release-please](https://github.com/googleapis/release-please) turns them into the version number and release notes:

- `fix:` for a bug fix
- `feat:` for a new feature
- `feat!:` for a change that users have to act on
- `docs:`, `test:`, `ci:`, `refactor:` or `chore:` for anything that does not need a release

release-please keeps a release pull request open. Merging it updates the version in `manifest.json` and publishes the GitHub release that the Home Assistant Marketplace offers to users.

## License

Contributions are licensed under the [MIT License](LICENSE). The project tooling is based on [ludeeus/integration_blueprint](https://github.com/ludeeus/integration_blueprint), also under the MIT License.
