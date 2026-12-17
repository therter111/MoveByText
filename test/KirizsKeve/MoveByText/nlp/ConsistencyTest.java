package KirizsKeve.MoveByText.nlp;

import KirizsKeve.MoveByText.TestSuite;
import KirizsKeve.MoveByText.command.CommandParser;
import KirizsKeve.MoveByText.command.FleetCommand;


import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static KirizsKeve.MoveByText.Check.*;

/**
 * Offline checks that files kept in step by hand still agree with the code:
 * - the system prompt (data/config/systemPrompt.txt): its faction ids, its example answers and its size scale;
 * - the typo distance (FactionNames.distance) against test/data/distance_cases.txt.
 *
 * Run main() from IntelliJ (working directory = the mod folder), or every offline suite with AllOfflineTests.
 */
public class ConsistencyTest {

    public static final TestSuite<Void> SUITE = TestSuite.plain("ConsistencyTest");

    private static void test(String name, TestSuite.PlainTest body) {
        SUITE.add(name, body);
    }

    private static final String DISTANCE_CASES = "test/data/distance_cases.txt";

    static {
        // ------------------------------------------------------------------------------------------
        // The system prompt
        // ------------------------------------------------------------------------------------------

        test("prompt: the faction ids it allows are exactly FactionNames' vanilla ids", () -> {
            Matcher m = Pattern.compile("faction_id is exactly one of: ([a-z_, ]+)\\.").matcher(prompt());
            check(m.find(), "no 'faction_id is exactly one of: ...' line in the prompt");
            same(FactionNames.ids(), new LinkedHashSet<>(Arrays.asList(m.group(1).split(",\\s*"))), "ids");
        });

        test("prompt: each vanilla faction has a description line, and nothing else has one", () -> {
            Set<String> described = new LinkedHashSet<>();
            Matcher m = Pattern.compile("(?m)^  ([a-z_]+): ").matcher(prompt());
            while (m.find()) described.add(m.group(1));
            same(FactionNames.ids(), described, "faction description lines");
        });

        test("prompt: every example answer is made of tags the game reads exactly as written", () -> {
            Matcher m = Pattern.compile("(?m)^Response: (.+)$").matcher(prompt());
            int examples = 0;
            List<String> problems = new ArrayList<>();
            while (m.find()) {
                examples++;
                String response = m.group(1).trim();
                if (response.equals(CommandBuilder.NONE)) continue;
                List<FleetCommand> commands = new CommandParser().parse(response);
                StringBuilder again = new StringBuilder();
                for (FleetCommand c : commands) {
                    again.append(c.toTag());
                    if (c.factionId() != null && !FactionNames.ids().contains(c.factionId())) {
                        problems.add(response + ": faction " + show(c.factionId()) + " is not a vanilla id");
                    }
                }
                // Anything that doesn't come back the same is extra text, a malformed tag or a size outside 1-300
                if (!again.toString().equals(response)) problems.add(response + " reads back as " + show(again.toString()));
            }
            check(examples >= 20, "only " + examples + " examples found; has the EXAMPLES format changed?");
            check(problems.isEmpty(), String.join("\n", problems));
        });

        test("prompt: its size scale is SizeWords' (every word in STEP 4 gives its tier)", () -> {
            Matcher m = Pattern.compile("(?m)^\\s+- (\\d+) for \\w+: (.+)$").matcher(prompt());
            int tiers = 0;
            List<String> problems = new ArrayList<>();
            while (m.find()) {
                tiers++;
                int points = Integer.parseInt(m.group(1));
                for (String word : m.group(2).split(",\\s*")) {
                    Integer tier = SizeWords.tier(word);
                    if (tier == null || tier != points) problems.add(show(word) + " is " + points + " in the prompt, " + tier + " in SizeWords");
                }
            }
            same(6, tiers, "size tiers found in the prompt");
            check(problems.isEmpty(), String.join("\n", problems));
        });

        test("prompt: its range and default size are FleetCommand's", () -> {
            Matcher range = Pattern.compile("fleet_points is a whole number from (\\d+) to (\\d+)").matcher(prompt());
            check(range.find(), "no 'fleet_points is a whole number from X to Y' in the prompt");
            same(FleetCommand.MIN_POINTS, Integer.parseInt(range.group(1)), "smallest");
            same(FleetCommand.MAX_POINTS, Integer.parseInt(range.group(2)), "largest");
            Matcher dflt = Pattern.compile("d\\) No number and no size word for that fleet: (\\d+)\\.").matcher(prompt());
            check(dflt.find(), "no 'd) No number and no size word for that fleet: N.' in the prompt");
            same(FleetCommand.DEFAULT_POINTS, Integer.parseInt(dflt.group(1)), "default");
        });

        // ------------------------------------------------------------------------------------------
        // The typo distance
        // ------------------------------------------------------------------------------------------

        test("distance: FactionNames.distance gives the table's answers", () -> {
            List<String> problems = new ArrayList<>();
            int cases = 0;
            List<String> lines = Files.readAllLines(Paths.get(DISTANCE_CASES), StandardCharsets.UTF_8);
            for (int n = 0; n < lines.size(); n++) {
                String line = lines.get(n).trim();
                if (line.isEmpty() || line.startsWith("#")) continue;
                String[] f = line.split("\\s+");
                String a = f[0].equals("-") ? "" : f[0], b = f[1].equals("-") ? "" : f[1];
                int got = FactionNames.distance(a, b);
                cases++;
                if (got != Integer.parseInt(f[2])) {
                    problems.add("line " + (n + 1) + ": distance(" + show(a) + ", " + show(b) + ") is " + got + ", the table says " + f[2]);
                }
            }
            check(cases >= 10, "only " + cases + " cases in " + DISTANCE_CASES);
            check(problems.isEmpty(), String.join("\n", problems));
        });
    }

    public static void main(String[] args) {
        SUITE.main(args);
    }

    // ------------------------------------------------------------------------------------------
    // Reading the files
    // ------------------------------------------------------------------------------------------

    /** The shipped prompt as a game without mod factions gets it. */
    private static String prompt() throws Exception {
        return SystemPrompt.fill(read(SystemPrompt.FILE), GameNames.NONE);
    }

    private static String read(String path) throws Exception {
        return new String(Files.readAllBytes(Paths.get(path)), StandardCharsets.UTF_8).replace("\r\n", "\n");
    }
}
