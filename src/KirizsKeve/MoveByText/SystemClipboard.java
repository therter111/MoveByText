package KirizsKeve.MoveByText;

import com.fs.starfarer.api.Global;
import org.lwjgl.Sys;

import java.awt.Toolkit;
import java.awt.datatransfer.StringSelection;

/**
 * The system clipboard, for the editor's Ctrl+C, Ctrl+X and Ctrl+V. It is read through LWJGL, as the game's own
 * text fields paste, and written through AWT, which LWJGL 2 has no call for. Neither may stop the editor: a
 * failure is logged and reported as nothing read or written. Game thread only.
 */
final class SystemClipboard {

    /** The two calls that reach the system. The offline tests put their own in place, never the player's clipboard. */
    interface Access {
        /** The clipboard's text, or null when it holds none. */
        String read();

        void write(String text);
    }

    /** LWJGL reads, AWT writes. */
    static final Access SYSTEM = new Access() {
        @Override
        public String read() {
            return Sys.getClipboard();
        }

        @Override
        public void write(String text) {
            Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new StringSelection(text), null);
        }
    };

    private static Access access = SYSTEM;

    private SystemClipboard() {
    }

    /** Puts another way to the clipboard in place, for the offline tests; null puts SYSTEM back. */
    static void use(Access other) {
        access = other == null ? SYSTEM : other;
    }

    /** The clipboard's text; empty when there is none or it can't be read. */
    static String read() {
        try {
            String text = access.read();
            return text != null ? text : "";
        } catch (RuntimeException | LinkageError e) {
            Global.getLogger(SystemClipboard.class).warn("Could not read the clipboard", e);
            return "";
        }
    }

    /** Puts text on the clipboard; false when that didn't work. */
    static boolean write(String text) {
        try {
            access.write(text);
            return true;
        } catch (RuntimeException | LinkageError e) {
            Global.getLogger(SystemClipboard.class).warn("Could not write to the clipboard", e);
            return false;
        }
    }
}
