package KirizsKeve.MoveByText;

import org.lwjgl.opengl.GL11;

import java.awt.Color;

/**
 * What the panels draw with: flat rectangles and lines in the game's OpenGL (GL11), under and over the game's own
 * buttons and labels. The panels draw only through current(), so the offline tests can put a recording canvas in
 * place (use) and check what would be drawn: GL11 itself needs the game's window. Game thread only.
 */
abstract class Canvas {

    /** The game's OpenGL. */
    static final Canvas GL = new Canvas() {
        @Override
        void begin() {
            GL11.glPushAttrib(GL11.GL_ENABLE_BIT | GL11.GL_COLOR_BUFFER_BIT | GL11.GL_CURRENT_BIT);
            GL11.glDisable(GL11.GL_TEXTURE_2D);
            GL11.glEnable(GL11.GL_BLEND);
            GL11.glBlendFunc(GL11.GL_SRC_ALPHA, GL11.GL_ONE_MINUS_SRC_ALPHA);
        }

        @Override
        void color(float red, float green, float blue, float alpha) {
            GL11.glColor4f(red, green, blue, alpha);
        }

        @Override
        void rect(float x1, float y1, float x2, float y2) {
            GL11.glRectf(x1, y1, x2, y2);
        }

        @Override
        void line(float x1, float y1, float x2, float y2) {
            GL11.glBegin(GL11.GL_LINES);
            GL11.glVertex2f(x1, y1);
            GL11.glVertex2f(x2, y2);
            GL11.glEnd();
        }

        @Override
        void outline(float x1, float y1, float x2, float y2) {
            GL11.glBegin(GL11.GL_LINE_LOOP);
            GL11.glVertex2f(x1, y1);
            GL11.glVertex2f(x2, y1);
            GL11.glVertex2f(x2, y2);
            GL11.glVertex2f(x1, y2);
            GL11.glEnd();
        }

        @Override
        void end() {
            GL11.glPopAttrib();
        }
    };

    private static Canvas current = GL;

    /** The canvas the panels draw on: GL, unless a test put another in place. */
    static Canvas current() {
        return current;
    }

    /** Puts a canvas in place, for the offline tests; null puts GL back. */
    static void use(Canvas canvas) {
        current = canvas == null ? GL : canvas;
    }

    /** Starts drawing flat shapes, blended by their alpha, without textures; end() puts the game's settings back. */
    abstract void begin();

    /** The color of what is drawn next, each part from 0 to 1. */
    abstract void color(float red, float green, float blue, float alpha);

    /** The color c, at this alpha. */
    final void color(Color c, float alpha) {
        color(c.getRed() / 255f, c.getGreen() / 255f, c.getBlue() / 255f, alpha);
    }

    /** A filled rectangle between two corners, in screen pixels from the bottom left (y upwards). */
    abstract void rect(float x1, float y1, float x2, float y2);

    /** A line one pixel wide. */
    abstract void line(float x1, float y1, float x2, float y2);

    /** A rectangle's outline, through (x1, y1), (x2, y1), (x2, y2) and (x1, y2). */
    abstract void outline(float x1, float y1, float x2, float y2);

    /** Ends what begin() started. */
    abstract void end();
}
