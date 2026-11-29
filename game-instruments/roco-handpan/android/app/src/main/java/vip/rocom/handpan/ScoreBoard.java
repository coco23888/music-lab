package vip.rocom.handpan;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Arrays;
import java.util.Comparator;

/** 页面贴进来的谱。只留时间和音高，给悬浮窗按。换谱时整份替换。 */
public final class ScoreBoard {
    public static final class Note {
        public final double time;
        public final int midi;

        public Note(double time, int midi) {
            this.time = time;
            this.midi = midi;
        }
    }

    public static final class Snapshot {
        public final String title;
        public final double rate;
        public final Note[] notes;

        public Snapshot(String title, double rate, Note[] notes) {
            this.title = title == null ? "" : title;
            this.rate = rate;
            this.notes = notes == null ? new Note[0] : notes;
        }
    }

    private static volatile Snapshot current = new Snapshot("", 1, new Note[0]);

    private ScoreBoard() {}

    public static Snapshot get() {
        return current;
    }

    public static void setJson(String json) throws JSONException {
        if (json == null || json.length() > 2_000_000) {
            current = new Snapshot("", 1, new Note[0]);
            return;
        }
        JSONObject object = new JSONObject(json);
        String title = object.optString("title", "");
        double rate = object.optDouble("rate", 1);
        if (!(rate > 0) || rate > 4) rate = 1;
        JSONArray array = object.optJSONArray("notes");
        int n = array == null ? 0 : Math.min(array.length(), 20000);
        Note[] notes = new Note[n];
        int kept = 0;
        for (int i = 0; i < n; i++) {
            JSONObject item = array.optJSONObject(i);
            if (item == null) continue;
            double time = item.optDouble("t", -1);
            int midi = item.optInt("m", -1);
            if (time < 0 || midi < 0 || midi > 127) continue;
            notes[kept++] = new Note(time, midi);
        }
        if (kept != notes.length) notes = Arrays.copyOf(notes, kept);
        Arrays.sort(notes, Comparator.comparingDouble(note -> note.time));
        current = new Snapshot(title, rate, notes);
    }
}
