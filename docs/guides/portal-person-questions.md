# Person questions on portal request forms

A catalogue item can ask a "person" question ("Who needs access?"). In the self-service portal the
requester answers it by typing part of a name and picking from the list.

## Whom requesters can find

**Admin › Portal › People › Whom requesters can find when naming someone** sets it for the whole
organisation:

| Choice                             | Requesters can find                      |
| ---------------------------------- | ---------------------------------------- |
| People at their site (the default) | people at the same site as the requester |
| People in their department         | people in the same department            |
| Everyone in the organisation       | every active person                      |

A requester with no site (or no department, for the second choice) finds nobody. They're never
shown everyone instead. Their own name is always in the list when it matches.

## What requesters see

- Names only. No e-mail address, phone number, job title or photo, and searching by e-mail or
  employee number finds nobody.
- At least two letters must be typed. The list shows at most 20 people, sorted by name.
  Arabic and Urdu spelling variants and small typos still match.
- Only active people. Disabled or erased people, service accounts and vendor support
  accounts never appear.

## Checked again when the request is sent

The server checks every person answer again under the same rule, whichever way the request
arrives. An answer naming someone the requester couldn't have found is refused, with the same
message as a person who doesn't exist, so the form doesn't reveal who exists outside their
scope. Staff who can see the people directory may name anyone active, as before.
