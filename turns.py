# keeps track of whose turn it is to talk, so your mic can be off while claude is busy
# this only does the thinking. jarvis.py tells it what's going on and presses the button

# all in secs
PAUSE = 0.5  # claude started talking and you've been quiet this long, so it's claude's turn
LONG_PAUSE = 1.2  # same, but claude only looks busy and hasn't said anything
NEVER_MIND = 10  # you got your mic back but didn't say anything
TOO_SOON = 2  # you kept talking this soon after your turn ended, so you weren't done
QUIET = 0.9  # claude has been quiet this long, so it's done
MAYBE_MORE = 4  # claude code just finished, give it a chance to tell you about it
BIG_JOB = 10  # claude worked this long, so you probably looked away
STUCK = 30  # a chat that looks busy this long without a word probably isn't
ECHO = 3  # claude stops when it hears you, so if you both talk this long, you're on speakers


class Turns:
    def __init__(self):
        # true if your mic can hear claude's voice, then "you" could be claude. none = no idea yet
        self.echo = None

    def new_call(self, now):
        self.you_talked = self.mic_heard = self.claude_talked = now - PAUSE
        self.busy_since = self.busy_until = self.both_since = self.alone_since = now
        self.busy = self.cut_in = False
        self.fresh = True  # you haven't said anything yet
        self.doing, self.doing_since = "", now
        self.give(now, yours=True, you_first=True)

    def give(self, now, yours, you_first=False):
        # you_first = claude has to wait until you've said something
        self.yours, self.since, self.you_first = yours, now, you_first
        self.job = 0  # how long claude worked this turn
        self.told_you = True  # false when something changed and claude hasn't said a word yet

    def quiet_for(self, now):
        # for the auto hang up, so it doesn't count while claude is busy
        if not self.yours or self.busy:
            return 0
        return now - max(self.you_talked, self.busy_until, self.since)

    def update(self, now, you, claude, doing):
        # you and claude = who's talking right now, doing = what voice.look said
        # comes back with what just changed, or nothing if it's still the same turn
        if doing != self.doing:
            if self.doing == "working":
                self.job += now - self.doing_since
            if self.doing == "working" or doing == "asking":
                self.told_you = False
            self.doing, self.doing_since = doing, now
        if you:
            self.mic_heard = now
        if claude:
            self.claude_talked = now
            if doing != "working":
                self.told_you = True

        talking = now - self.claude_talked < 0.4  # there's tiny gaps between words
        stuck = now - max(self.doing_since, self.claude_talked) > STUCK
        # an old chat can look like it's thinking too, so that only counts once you said something
        thinking = doing == "thinking" and not stuck and not self.fresh
        self.busy = talking or doing == "working" or thinking
        if self.busy:
            self.busy_until = now
        else:
            self.busy_since = now

        if not talking:
            self.cut_in = False
        if not talking or now - self.mic_heard >= PAUSE:
            self.both_since = now
        if not talking or you:
            self.alone_since = now
        if now - self.both_since >= ECHO:
            self.echo = True
        elif now - self.alone_since >= ECHO:
            self.echo = False
        just_echo = self.echo and talking
        if you and not just_echo:
            self.you_talked = now

        if self.yours:
            # right after "hey jarvis" it's just the end of that
            if you and now - self.since > 0.6 and not just_echo:
                self.you_first = self.fresh = False
            if self.claude_talked > self.since and now - self.busy_until >= QUIET:
                self.you_first = False  # claude stopped talking, so it probably heard you
            pause = NEVER_MIND if self.you_first else PAUSE if talking else LONG_PAUSE
            quiet = now - max(self.you_talked, self.since)
            done = quiet >= pause or just_echo and not self.you_first
            if self.busy and done and now - self.busy_since >= PAUSE:
                if self.cut_in:
                    self.echo = True  # that didn't stop claude, so it wasn't really you
                self.give(now, yours=False)
                return "claude's turn"
            return None

        if you and now - self.since < TOO_SOON and not just_echo:
            self.cut_in = talking
            self.give(now, yours=True)
            return "you kept going"
        if now - self.busy_until < (QUIET if self.told_you else MAYBE_MORE):
            return None
        news = "your turn"
        if not self.told_you:
            if doing == "asking":
                news = "claude is asking"
            elif self.job >= BIG_JOB:
                news = "job done"
        self.give(now, yours=True)
        return news
