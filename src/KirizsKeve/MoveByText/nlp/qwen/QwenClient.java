package KirizsKeve.MoveByText.nlp.qwen;

import KirizsKeve.MoveByText.nlp.ChatBackend;
import KirizsKeve.MoveByText.nlp.ChatHistory;
import KirizsKeve.MoveByText.nlp.HttpEndpoint;
import KirizsKeve.MoveByText.nlp.Settings;
import org.json.JSONArray;
import org.json.JSONObject;

import java.net.HttpURLConnection;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Sends text to a locally run Qwen server (e.g. Qwen 3.5 9B) and hands the
 * reply back through a callback. Works the same way as GeminiClient (both are ChatBackends):
 *
 * - Uses only the JDK (HttpURLConnection) and the org.json that ships with Starsector.
 * - Every request runs on one background thread, so the game never freezes while waiting.
 * - IMPORTANT: the Callback is invoked on that BACKGROUND thread. Do not touch Starsector objects from it.
 * - Keeps a short conversation history so follow-up messages have context.
 *
 * It uses the server's own /api/v1/generate endpoint and builds the chat prompt here, in ChatML, the format
 * Qwen models use. That way the Qwen server needs no chat template settings, and thinking can be switched off the
 * way Qwen's own template does it: by starting the answer with an empty <think></think> block.
 * A model family that doesn't use ChatML (Llama, Gemma, Mistral...) would need its own format here.
 *
 * The system prompt goes in the server's "memory" field, which is never cut: when the chat outgrows the
 * context size the Qwen server was started with, it drops the oldest messages instead.
 *
 * Settings come from data/config/llmdata.json: "systemPrompt" at the top (shared with Gemini) and a
 * "qwen" object with these fields:
 *   url             (required) e.g. "http://localhost:5001"
 *   password        only if the Qwen server was started with --password
 *   think           false (default) answers right away; true lets the model reason first, which is much slower
 *   maxOutputTokens longest reply, default 512. Stops a confused model from rambling for a minute.
 *   temperature     lower = more consistent answers; the server's default (0.7) when not set
 *   timeoutSeconds  how long to wait for an answer, default 120
 */
public class QwenClient extends ChatBackend {

    private static final int DEFAULT_MAX_OUTPUT_TOKENS = 512;
    private static final int DEFAULT_TIMEOUT_SECONDS = 120;
    private static final int CONNECT_TIMEOUT_MS = 10000;

    // ChatML, as in Qwen 3.5's chat template
    private static final String TURN_START = "<|im_start|>";
    private static final String TURN_END = "<|im_end|>";
    /** Start of the answer with thinking off: an empty thinking block, like Qwen's template with enable_thinking=false. */
    static final String ANSWER_NO_THINK = TURN_START + "assistant\n<think>\n\n</think>\n\n";
    /** Start of the answer with thinking on. */
    static final String ANSWER_THINK = TURN_START + "assistant\n<think>\n";
    /** Stops generation at the end of the answer, before the model writes the next turn itself. */
    private static final String[] STOP_SEQUENCES = {TURN_END, TURN_START};
    /**
     * ChatML markers in player text would be read as real turn boundaries (the server parses special tokens
     * in the prompt), so a sentence could fake a system message. They are removed before sending.
     */
    private static final Pattern CONTROL_TOKEN = Pattern.compile("<\\|(im_start|im_end|endoftext)\\|>");

    private static final Pattern THINK_OPEN = Pattern.compile("<think>", Pattern.CASE_INSENSITIVE);
    private static final Pattern THINK_CLOSE = Pattern.compile("</think>", Pattern.CASE_INSENSITIVE);

    /** Server address without a trailing slash, e.g. "http://localhost:5001". */
    private final String url;
    /** null = no password. */
    private final String password;
    private final String systemPrompt;
    private final boolean think;
    private final int maxOutputTokens;
    /** null = not set, so the Qwen server uses its default. */
    private final Double temperature;
    /** null when qwen.url is missing. */
    private final HttpEndpoint server;

    /** Create this on the game thread (e.g. in onGameLoad) because it reads the settings file. */
    public QwenClient() {
        this(Settings.load());
    }

    /** Takes the settings directly, so tests can run outside the game. */
    public QwenClient(JSONObject cfg) {
        this(new Settings(cfg));
    }

    private QwenClient(Settings root) {
        super(root.block("qwen").timeoutMs("timeoutSeconds", DEFAULT_TIMEOUT_SECONDS), "assistant");
        Settings k = root.block("qwen");

        this.url = normalizeUrl(k.text("url"));
        this.password = k.text("password");
        this.systemPrompt = root.text("systemPrompt");
        this.think = k.flag("think", false);
        this.maxOutputTokens = k.integer("maxOutputTokens", DEFAULT_MAX_OUTPUT_TOKENS);

        double temp = k.number("temperature", Double.NaN);
        this.temperature = (Double.isNaN(temp) || temp < 0) ? null : Double.valueOf(temp);

        require("qwen.url", url);
        require("systemPrompt", systemPrompt);

        this.server = url == null ? null : new QwenEndpoint();
        logReady(" at " + url + (think ? " (thinking on)" : ""));
    }

    /** The Qwen server: the password as a bearer token, and what to check when it can't be reached. */
    private final class QwenEndpoint extends HttpEndpoint {
        QwenEndpoint() {
            super(url, CONNECT_TIMEOUT_MS);
        }

        @Override
        protected void prepare(HttpURLConnection conn) {
            if (password != null) {
                conn.setRequestProperty("Authorization", "Bearer " + password); // header keeps it out of URLs/logs
            }
        }

        @Override
        protected String cannotFind() {
            return "Can't find " + url + ". Is the address in qwen.url right? It is usually http://localhost:5001.";
        }

        @Override
        protected String cannotConnect() {
            return "Can't connect to the Qwen server at " + url + ". Is it running with the model loaded,"
                    + " and is the port in qwen.url (usually 5001) right?";
        }

        @Override
        protected String timedOut(boolean connecting, int readTimeoutMs) {
            return connecting
                    ? "Timed out connecting to the Qwen server at " + url + ". Is it running with the model loaded?"
                    : "The Qwen server at " + url + " gave no answer within " + readTimeoutMs / 1000
                    + " s. It may be busy with another request; try again (or raise qwen.timeoutSeconds).";
        }

        @Override
        protected String httpError(int code, String responseText) {
            String hint = (code == 401)
                    ? " (the Qwen server was started with --password: put the same password in qwen.password)" : "";
            return "The Qwen server returned HTTP " + code + ": " + responseText + hint;
        }
    }

    /** Accepts "localhost:5001", "http://localhost:5001/" or the address with /api or /api/v1/generate after it. */
    static String normalizeUrl(String url) {
        return HttpEndpoint.normalizeUrl(url, "/api/v1/generate", "/api/v1", "/api", "/v1");
    }

    @Override
    protected String displayName() {
        return "Qwen";
    }

    /** The Qwen server serves whatever model it was started with; loadedModel() asks the server for its name. */
    @Override
    public String modelName() {
        return "Qwen";
    }

    /**
     * Asks the server which model file it has loaded, e.g. "Qwen3.5-9B-Q6_K". Blocking, so for
     * tests and tools only - never call this from the game thread.
     */
    @Override
    public String loadedModel() throws Exception {
        if (url == null) throw new IllegalStateException("qwen.url is not set");
        String response = server.send("GET", "/api/v1/model", null, readTimeoutMs());
        return new JSONObject(response).optString("result", "?");
    }

    private static String turn(String role, String text) {
        return TURN_START + role + "\n" + CONTROL_TOKEN.matcher(text).replaceAll("") + TURN_END + "\n";
    }

    @Override
    protected String request(String userText) throws Exception {
        StringBuilder prompt = new StringBuilder();
        for (ChatHistory.Turn t : history()) {
            prompt.append(turn(t.role(), t.text()));
        }
        prompt.append(turn("user", userText));
        prompt.append(think ? ANSWER_THINK : ANSWER_NO_THINK);

        JSONObject body = new JSONObject();
        body.put("memory", turn("system", systemPrompt));
        body.put("prompt", prompt.toString());
        if (maxOutputTokens > 0) body.put("max_length", maxOutputTokens);
        if (temperature != null) body.put("temperature", temperature.doubleValue());
        JSONArray stops = new JSONArray();
        for (String s : STOP_SEQUENCES) stops.put(s);
        body.put("stop_sequence", stops);
        body.put("trim_stop", true); // leave the stop sequence out of the reply
        body.put("replace_instruct_placeholders", false); // send player text as written, even "{{[INPUT]}}"

        log().info("Sending HTTP request to the Qwen server at " + url + "...");
        return parseReply(server.send("POST", "/api/v1/generate", body.toString(), readTimeoutMs()));
    }

    private String parseReply(String responseText) throws Exception {
        JSONObject json = new JSONObject(responseText);

        JSONArray results = json.optJSONArray("results");
        if (results == null || results.length() == 0) {
            throw new RuntimeException("The Qwen server returned no results: " + responseText);
        }

        JSONObject result = results.getJSONObject(0);
        String text = stripThinking(result.optString("text", ""), think).trim();

        if (text.isEmpty()) {
            String reason = result.optString("finish_reason", "unknown");
            String hint = reason.equals("length")
                    ? " It ran out of tokens, raise qwen.maxOutputTokens (or set qwen.think to false)."
                    : "";
            throw new RuntimeException("The Qwen server returned an empty reply (finish_reason=" + reason + ")." + hint);
        }
        return text;
    }

    /**
     * Removes the model's reasoning: everything up to the last </think>, and anything after an unclosed
     * <think>. Reasoning often quotes example tags like <SPAWN:pirates:225>, and the game would run those
     * as real commands. With thinking on, the prompt already opened the block (startsInThinking), so a reply
     * without </think> was cut off mid-thought and holds no answer at all.
     */
    static String stripThinking(String text, boolean startsInThinking) {
        Matcher close = THINK_CLOSE.matcher(text);
        int end = -1;
        while (close.find()) end = close.end();
        if (end >= 0) {
            text = text.substring(end);
        } else if (startsInThinking) {
            return "";
        }

        Matcher open = THINK_OPEN.matcher(text);
        if (open.find()) {
            text = text.substring(0, open.start()); // cut off while still thinking: no answer after it
        }
        return text;
    }
}
