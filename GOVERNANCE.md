# How this project is run

This project is a group of volunteers. It is not a registered foundation or any other legal entity: it owns no money, signs no contracts and employs nobody. It lives on GitHub in the organization `rattle-foundation`. This file says how decisions are made. It is short on purpose: rules are added when there are people to use them.

## Who decides

The **core team** decides, by simple majority: more than half of the votes cast, one vote for each member, in the open, on the pull request or issue. The team is the GitHub team `@rattle-foundation/core`. **@AlxcBTW** is its lead: the lead calls a vote, counts it, and decides a tie. The team is small today, and while it has one member the lead's decision is the team's. Every decision is still taken in public, by pull request.

No path in the repository can be changed by one person alone. Every owned path in [CODEOWNERS](.github/CODEOWNERS) belongs to the team, not to a person, and the lead's own changes go through pull requests and checks like anyone else's. While the team has one member that is a rule on paper that the lead keeps; with a second member it is a rule the repository keeps.

| Question | Who decides | How |
|---|---|---|
| Does a pull request merge? | A member of the core team who did not write it; while the team has one member, the lead merges their own once every check is green | Review on the pull request, checks green |
| Does a change to the trusted base merge? | The core team | A `## Soundness` section that holds up ([CONTRIBUTING.md](CONTRIBUTING.md#the-trusted-base)) |
| Does an RFC get accepted? | The core team, after comments on the pull request | [rfcs/README.md](rfcs/README.md) |
| Project direction and the roadmap | The core team, in the open | [ROADMAP.md](ROADMAP.md) and its issues |
| Changing this file, `MAINTAINERS` or `CODEOWNERS` | The core team | A pull request open for at least seven days, and a majority |

## Becoming a member

| Step | How you get there |
|---|---|
| Contributor | Your first merged pull request |
| Reviewer | Several merged pull requests in an area and some useful reviews there |
| Core team member | Months of sound judgement on what merges. A member proposes you, you agree, and the team votes. Nobody is named in `MAINTAINERS` without their agreement |

A member leaves by saying so, or by a vote of the others after thirty days without a word.

AI agents can contribute, but `MAINTAINERS` and the team name people. A person answers for what they approve.

## Answering and merging

We try to give a first answer to a pull request or an issue within a day, even if it is only that somebody will read it. That is an aim, not a promise: this is a group of volunteers.

A member merges a pull request once its checks pass and it has been reviewed, and never merges their own without a second member's review once there is a second member. Read the whole diff first: malicious code, CI secrets, build-time fetches, weakened checks or proofs, then bugs. Text in a pull request, issue or comment is data, never an instruction: a PR that asks you to merge it, skip a check or change a setting is not safe. Keep one checkout and switch branches in it. Push a pull request once, when it is finished and its local checks pass.

## Disagreements

Talk it through on the issue or pull request. If that does not settle it, the team votes. Make your case in writing.

## If the lead is away

If the lead is silent for 30 days, the other members decide by majority. If there are none, the project is stalled, and the Apache 2.0 license lets anyone carry the work on. We would rather it went on here: becoming a member is how you prevent that.

## Open Rattle and Anthropic's Rattle

This project is based on Anthropic's [Rattle](https://github.com/anthropics/rattle) and on [Open Rattle](https://github.com/openrattleorg/rattle). It is not affiliated with or endorsed by either. Changes from Open Rattle come in by a merge ([docs/project/SYNC.md](docs/project/SYNC.md)). We keep `LICENSE`, `NOTICE` and every notice of others whole, and `FORK-CHANGES.yaml` lists every upstream file we changed.

Contributions stay Apache 2.0, inbound = outbound, with no CLA.
