package KirizsKeve.MoveByText.nlp;

import KirizsKeve.MoveByText.nlp.gemini.GeminiClient;
import KirizsKeve.MoveByText.nlp.qwen.QwenClient;
import KirizsKeve.MoveByText.nlp.rasa.RasaClient;
import com.fs.starfarer.api.Global;
import org.json.JSONObject;

/**
 * The backends the player can pick with "provider" in data/config/llmdata.json:
 * - "gemini": GeminiClient sends the text to Google's Gemini API.
 * - "qwen": QwenClient sends it to a locally run Qwen server.
 * - "rasa": RasaClient reads it with a Rasa NLU server instead: intent classification and entity extraction, no LLM.
 * Rasa is the default: it runs on this PC and needs no key. A file without "provider" gets Rasa, unless it holds a
 * real Gemini API key: those are older settings files, from before there was a choice, and they keep Gemini.
 */
public enum Provider {

    GEMINI("gemini") {
        @Override
        public Backend create(JSONObject cfg) {
            return new GeminiClient(cfg);
        }
    },
    QWEN("qwen") {
        @Override
        public Backend create(JSONObject cfg) {
            return new QwenClient(cfg);
        }
    },
    RASA("rasa") {
        @Override
        public Backend create(JSONObject cfg) {
            return new RasaClient(cfg);
        }
    };

    private final String id;

    Provider(String id) {
        this.id = id;
    }

    /** The name in the settings file, e.g. "qwen". */
    public String id() {
        return id;
    }

    /** This provider's backend for the given settings. Takes them directly, so tests can run outside the game. */
    public abstract Backend create(JSONObject cfg);

    /** The provider used when the settings name none (and hold no Gemini key) or name an unknown one. */
    public static final Provider DEFAULT = RASA;

    /**
     * The provider the settings pick. Without a "provider": Gemini if the file holds a real Gemini API key (an older
     * settings file), else Rasa. An unknown name gives Rasa, with a warning.
     */
    public static Provider of(JSONObject cfg) {
        if (!cfg.has("provider")) return GeminiClient.hasKey(cfg) ? GEMINI : DEFAULT;
        String name = cfg.optString("provider", DEFAULT.id).trim().toLowerCase();
        for (Provider p : values()) {
            if (p.id.equals(name)) return p;
        }
        Global.getLogger(Provider.class).warn("Unknown provider \"" + name + "\" in " + Settings.FILE + ", using "
                + DEFAULT.id + ". Use \"rasa\", \"qwen\" or \"gemini\".");
        return DEFAULT;
    }

    /** The backend the settings pick. */
    public static Backend backendFor(JSONObject cfg) {
        return of(cfg).create(cfg);
    }

    /**
     * The backend the settings file picks. Call on the game thread: it reads the file. The mod's own onGameLoad uses
     * backendFor(Settings.load(names)) instead, to read the file once for the backend and the panel.
     */
    public static Backend load() {
        return backendFor(Settings.load());
    }
}
