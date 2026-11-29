# Demo recording script (about 2 minutes)

## Before you hit record

1. Resolve: open **Austria grossglockner**, Edit page, timeline **"Demo"** (a copy of v6
   that Claude makes for you — ask it in step 0). Zoom the timeline out so all of V1 is visible.
2. Claude desktop app: a **new** Code session (so it loads the `resolve-codemode` tools).
3. Arrange the windows side by side: Claude on the left, Resolve on the right.
4. Record with **Cmd+Shift+5 → Record Selected Portion**, covering both windows.

Step 0 (before recording), paste in Claude:

> Using resolve-codemode: duplicate the timeline "Pfarrwerfen to Grossglockner v6" as "Demo" and make it current. Apply directly, no snapshot.

## Recording

**Shot 1: the ask (show the prompt being typed)**

> Color every clip on video track 1 by length: under 5 s Orange, 5 to 10 s Green, over 10 s Blue. Then put a red marker on the 3 longest shots, named with their length. Show me the dry run first.

What viewers see: Claude calls `search_api` once or twice, then `execute` in **dry run**. The
result lists every change it *would* make, and Resolve doesn't change. Pause on that list for a second.

**Shot 2: apply**

> Looks good, apply it.

What viewers see: one `execute(mode="apply")` call, and the whole V1 track changes colour at
once in Resolve, with three red markers. Point out that it was one call and about 2 seconds.

**Shot 3: Claude checks its own work**

> Show me the frames at the three markers.

What viewers see: `look` returns three frames from the timeline (the drive and the snowy pass).

**Shot 4: undo**

> Roll it back.

What viewers see: `rollback`, and the colours and markers disappear. The edited version is kept
in the timeline list under a new name.

## After recording

Ask Claude to delete the "Demo" timelines. Trim the clip and add the captions below.

## Caption ideas

- "52 tools → 4 tools"
- "Dry run against the real project: nothing changes until you say so"
- "One program, one round trip"
- "Automatic snapshot + rollback"
