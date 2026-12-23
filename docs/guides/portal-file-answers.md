# File questions on portal request forms

A catalogue item can ask for files ("Photo of the damage"), as a question of its own or as a
column of a table question. In the self-service portal the requester drops files in, picks
them, or takes a photo on a phone. A file question can be required.

## What happens to a file

- It goes up as the requester's own draft. Nobody else can see or use it.
- It's checked for malware before anyone can open it. While being checked it shows
  "Checking for malware", and it opens only once it's ready.
- The organisation's file rules apply: the largest file allowed, blocked file types, and how
  many files at once (counted over the whole request, not per question). They're set under
  **Admin › Files**.
- When the request is sent, the files move onto the request in the same save. They then appear
  in the request's attachments for the requester and for the team. The answer itself only says
  how many files there are.

## What is refused

The server checks every file again when the request is sent, whichever way it arrives:

- a file that isn't the requester's own draft (someone else's, from another organisation, or
  already used elsewhere);
- a file that was deleted, or blocked as malware;
- the same file under two questions.

Each is refused on its own question with the same wording as a file that doesn't exist, so
nothing is revealed about anyone else's files. A refused request moves no files.

"Request again" starts without the earlier files, and the portal form keeps no saved draft,
so files are always added when the request is sent.
