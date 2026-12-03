package KirizsKeve.MoveByText;

import com.fs.starfarer.api.EveryFrameScript;
import com.fs.starfarer.api.GameState;
import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.ui.UIPanelAPI;
import com.fs.starfarer.campaign.CampaignState;
import com.fs.state.AppDriver;
import com.fs.state.AppState;
import org.apache.log4j.Logger;

import rolflectionlib.util.RolfLectionUtil;

import static KirizsKeve.MoveByText.MoveByTextImpl.pollReply;

public class CampaignMultiLineScreenPlugin implements EveryFrameScript {

    /** Adding the panel is tried on this many frames; after that something is really wrong and it gives up. */
    private static final int MAX_INJECT_ATTEMPTS = 5;

    /** Finds the campaign screen to put the panel on. In the game that takes reflection (findScreen). */
    interface ScreenFinder {
        UIPanelAPI find() throws Exception;
    }

    private final Logger log = Global.getLogger(CampaignMultiLineScreenPlugin.class);

    private final ScreenFinder finder;
    private final EditorHost host;
    private boolean injected = false;
    private int failedAttempts = 0;
    private MultiLineTextFieldPanel panel;

    /** The campaign screen through reflection, and the mod's console as the panel's host. */
    public CampaignMultiLineScreenPlugin() {
        this(CampaignMultiLineScreenPlugin::findScreen, MoveByTextImpl.host());
    }

    /** The offline tests give a fake screen (or one that can't be found) and a fake host here. */
    CampaignMultiLineScreenPlugin(ScreenFinder finder, EditorHost host) {
        this.finder = finder;
        this.host = host;
    }

    @Override
    public boolean isDone() {
        return false; // Keep the script alive forever
    }

    @Override
    public boolean runWhilePaused() {
        return true; // We want to process UI interactions/rendering even when paused
    }

    @Override
    public void advance(float amount) {
        // 1. Check if we are in the campaign state as per documentation
        if (Global.getSettings().getCurrentState() != GameState.CAMPAIGN) return;
        pollReply();
        if (injected) {
            follow(Global.getSector().getCampaignUI());
            return;
        }
        // 2. Inject the panel from advance, once
        if (failedAttempts >= MAX_INJECT_ATTEMPTS) return;

        try {
            // 3. Find the campaign screen, then create the panel and inject it into it
            inject(finder.find(), host);
        } catch (Exception e) {
            failedAttempts++;
            boolean givingUp = failedAttempts >= MAX_INJECT_ATTEMPTS;
            log.error("Could not add the MoveByText editor to the campaign screen (attempt " + failedAttempts + " of "
                    + MAX_INJECT_ATTEMPTS + (givingUp ? ", giving up until the next game load" : "") + ")", e);
        }
    }

    /** CampaignState.getScreenPanel() through reflection, as outlined in 'The UI Tree' section. Only in the game. */
    private static UIPanelAPI findScreen() throws Exception {
        final Object getScreenPanelMethod = RolfLectionUtil.getMethod("getScreenPanel", CampaignState.class);
        final AppState campaignState = AppDriver.getInstance().getCurrentState();
        return (UIPanelAPI) RolfLectionUtil.invokeMethodDirectly(getScreenPanelMethod, campaignState);
    }

    /**
     * Makes the panel and puts it on the screen: where the player dragged it, else at panelPosition, else at the left
     * edge, and always all of it on the screen. From then on advance() only shows or hides it. The screen comes from
     * the game through reflection, which only works in the game; the offline tests give a fake one here.
     */
    void inject(UIPanelAPI screen, EditorHost host) {
        panel = new MultiLineTextFieldPanel(host);
        float[] at = host.state().position != null ? host.state().position
                : host.startPosition() != null ? host.startPosition() : PanelPlacement.defaultTopLeft();
        at = PanelPlacement.clamp(at[0], at[1], panel.width(), panel.height(),
                Global.getSettings().getScreenWidth(), Global.getSettings().getScreenHeight());
        panel.attachTo(screen, at[0], at[1]);
        injected = true;
    }

    /** The panel inject() made; null before. */
    MultiLineTextFieldPanel panel() {
        return panel;
    }

    /** Off the screen while the UI is hidden (H), a dialog or menu is open, or a core tab (map, intel...); else on it. */
    private void follow(com.fs.starfarer.api.campaign.CampaignUIAPI ui) {
        boolean show = shouldShow(ui);
        if (show != panel.isShown()) {
            log.info("MoveByText panel " + (show ? "shown again" : "hidden while the campaign UI is hidden or covered"));
            panel.setShown(show);
        }
    }

    /** Whether the panel belongs on the screen now: not while the UI is hidden or covered by a dialog, menu or tab. */
    static boolean shouldShow(com.fs.starfarer.api.campaign.CampaignUIAPI ui) {
        if (ui == null) return true;
        return !ui.isHideUI() && !ui.isShowingDialog() && !ui.isShowingMenu() && ui.getCurrentCoreTab() == null;
    }
}
