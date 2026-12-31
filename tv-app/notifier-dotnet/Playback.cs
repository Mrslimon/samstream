using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;
using Tizen;

namespace Notifier
{
    // Playing or paused, read from the video decoder. No app on the TV reports
    // it, but the decoder raises a hardware interrupt that any app can count in
    // /proc/interrupts. The idea and the sdp_dv figures are @Blacksuite's.
    //
    // The line has a different name on different TVs, so the first read (right
    // after install) marks the one this TV has. Without a match, the state stays
    // unknown and nothing else runs.
    //   sdp_dv   (QE55Q64D): playing ~50/s, paused ~24/s, no video 0
    //   sdp_ovde (QN800C):   playing ~55-131/s by frame rate, paused 0, no
    //                        video 0. Paused is told from no video by
    //                        sdp_dp_sysi (~40-84/s paused, 0 with no video).
    //   sdp_mfc  (QN800C):   a second decoder, ~75/s on Samsung TV Plus, which
    //                        leaves sdp_ovde at 0. Counted with sdp_ovde, or
    //                        live TV would read as paused.
    //   imvq-mfc-dec (GU55AU7199, 2021, Tizen 6.0, Novatek): one per frame:
    //                        ~125/s YouTube, 25/s a 25 fps IPTV stream; paused
    //                        0, no video 0. No line tells paused from
    //                        no video, so an idle decoder reads as paused; the
    //                        Home screen still shows "on" (media_player.py).
    //   sdp_dvde (QE55Q60T, 2020, Tizen 5.5): Prime Video ~75/s playing,
    //                        23-25/s paused, 0 in the menu.
    internal sealed class Playback
    {
        private const string Tag = "SAMSTREAM_NOTI";
        private const string Source = "/proc/interrupts";
        private const int PeriodMs = 500;

        // Calibration, in interrupts per second.
        private const long DvPlaying = 38;
        private const long DvPaused = 14;
        private const long OvdePlaying = 10;
        private const long SysiPaused = 20;
        private const long MfcPlaying = 10;

        // In order of preference.
        private static readonly string[] Lines = { "sdp_dv", "sdp_ovde", "imvq-mfc-dec", "sdp_dvde" };
        private const string Display = "sdp_dp_sysi";
        private const string SecondDecoder = "sdp_mfc";

        private const long CandidatesMs = 2000;
        private const int MaxCandidates = 40;
        private static readonly Regex Candidate = new Regex(
            @"(?<![\w-])(?:sdp[_-][\w-]+|[\w-]*(?:vdec|mfc)[\w-]*)");

        private readonly object _lock = new object();
        private string _line = string.Empty;
        private string _state = string.Empty;
        private long _rate;
        private string _lines = string.Empty;

        public void Start()
        {
            var thread = new Thread(Watch) { IsBackground = true };
            thread.Start();
        }

        // {"line":"sdp_dv","state":"playing","rate":50,"lines":{"sdp_dv":50}};
        // empty until known. Every text is one of this file's own constants or a
        // name matched by Candidate, so nothing needs escaping.
        public string Json()
        {
            lock (_lock)
            {
                return "{\"line\":\"" + _line + "\",\"state\":\"" + _state +
                    "\",\"rate\":" + _rate + ",\"lines\":{" + _lines + "}}";
            }
        }

        private void Watch()
        {
            try
            {
                string[] text = File.ReadAllLines(Source);
                string line = Lines.FirstOrDefault(name => Count(text, name) >= 0);
                if (line == null)
                {
                    Log.Error(Tag, "PLAYBACK no known decoder line");
                    return;
                }
                Log.Error(Tag, "PLAYBACK " + line);
                lock (_lock)
                {
                    _line = line;
                }

                // Two samples back, so each rate covers about one second.
                var clock = System.Diagnostics.Stopwatch.StartNew();
                var before = Sample(File.ReadAllLines(Source), line, 0);
                var last = before;
                string seen = string.Empty;
                var counted = Candidates(text);
                long countedAt = clock.ElapsedMilliseconds;
                while (true)
                {
                    Thread.Sleep(PeriodMs);
                    text = File.ReadAllLines(Source);
                    var now = Sample(text, line, clock.ElapsedMilliseconds);
                    if (now.at - countedAt >= CandidatesMs)
                    {
                        var counts = Candidates(text);
                        string rates = Rates(counted, counts, now.at - countedAt);
                        lock (_lock)
                        {
                            _lines = rates;
                        }
                        counted = counts;
                        countedAt = now.at;
                    }
                    long span = now.at - before.at;
                    if (span > 0 && last.at > before.at)
                    {
                        long rate = (now.decoder - before.decoder) * 1000 / span;
                        long display = (now.display - before.display) * 1000 / span;
                        string state = Classify(line, rate, display);
                        lock (_lock)
                        {
                            _rate = rate;
                            // Starting and stopping video blips for half a
                            // second: a state counts once it shows twice.
                            if (state == seen)
                            {
                                _state = state;
                            }
                        }
                        seen = state;
                    }
                    before = last;
                    last = now;
                }
            }
            catch (Exception ex)
            {
                Log.Error(Tag, "PLAYBACK_FAIL " + ex.GetType().Name + ": " + ex.Message);
                lock (_lock)
                {
                    _state = string.Empty;
                }
            }
        }

        // Every line that could tell playing from paused, by name, with what it
        // has counted. Only reported (in diagnostics), for a TV whose line above
        // counts the same whatever it shows (#70).
        private static Dictionary<string, long> Candidates(string[] text)
        {
            var counts = new Dictionary<string, long>();
            foreach (string row in text.Skip(1))
            {
                foreach (Match match in Candidate.Matches(row))
                {
                    if (counts.Count < MaxCandidates && !counts.ContainsKey(match.Value))
                    {
                        counts[match.Value] = Count(text, match.Value);
                    }
                }
            }
            return counts;
        }

        private static string Rates(
            Dictionary<string, long> before, Dictionary<string, long> now, long span) =>
            string.Join(",", now.Where(pair => before.ContainsKey(pair.Key)).Select(
                pair => "\"" + pair.Key + "\":" + (pair.Value - before[pair.Key]) * 1000 / span));

        private static (long decoder, long display, long at) Sample(
            string[] text, string line, long at)
        {
            long decoder = Count(text, line);
            // A TV without the second decoder counts -1: nothing to add.
            if (line == "sdp_ovde")
            {
                decoder += Math.Max(Count(text, SecondDecoder), 0);
            }
            return (decoder, Count(text, Display), at);
        }

        private static string Classify(string line, long rate, long display)
        {
            if (line == "sdp_dv" || line == "sdp_dvde")
            {
                return rate >= DvPlaying ? "playing" : rate >= DvPaused ? "paused" : "none";
            }
            if (line == "imvq-mfc-dec")
            {
                return rate >= MfcPlaying ? "playing" : "paused";
            }
            return rate >= OvdePlaying ? "playing" : display >= SysiPaused ? "paused" : "none";
        }

        // Interrupts counted so far on every CPU, or -1 if no line has the name.
        private static long Count(string[] text, string name)
        {
            if (text.Length == 0)
            {
                return -1;
            }
            int cpus = Words(text[0]).Count(w => w.StartsWith("CPU", StringComparison.Ordinal));
            // sdp_dv must not match a longer name such as sdp_dvx.
            var match = new Regex(Regex.Escape(name) + "(?![A-Za-z])");
            long total = -1;
            foreach (string row in text.Skip(1).Where(r => match.IsMatch(r)))
            {
                long sum = Words(row).Skip(1).Take(cpus)
                    .Sum(w => long.TryParse(w, out long n) ? n : 0);
                total = Math.Max(total, 0) + sum;
            }
            return total;
        }

        private static string[] Words(string row) =>
            row.Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
    }
}
