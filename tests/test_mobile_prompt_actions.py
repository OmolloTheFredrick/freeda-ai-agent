"""Mobile user prompts expose copy and edit actions in transcript history."""
from pathlib import Path


APP = Path(__file__).parents[1] / "freeda-mobile/expo-freda-mobile/src/app/index.tsx"


def test_prompt_actions_copy_the_visible_prompt_and_reuse_clipboard():
    source = APP.read_text(encoding="utf-8")
    assert "function PromptActions({ text, onEdit }" in source
    assert "Clipboard.setStringAsync(text)" in source
    assert "accessibilityLabel={copied ? 'Prompt copied' : 'Copy prompt'}" in source


def test_prompt_edit_places_text_in_the_composer_and_focuses_it():
    source = APP.read_text(encoding="utf-8")
    assert "const editPrompt = (text: string) =>" in source
    assert "setInputText(text)" in source
    assert "composerInputRef.current?.focus()" in source


def test_history_and_recovered_user_prompts_both_render_actions():
    source = APP.read_text(encoding="utf-8")
    assert "<PromptActions text={body} onEdit={editPrompt} />" in source
    assert "<PromptActions text={adoptedPrompt} onEdit={editPrompt} />" in source


def test_system_and_injected_prompt_fold_is_attached_before_turn_progress():
    source = APP.read_text(encoding="utf-8")
    assert "function PromptDisclosure({ details }" in source
    assert "System &amp; injected prompts" in source
    assert "<PromptDisclosure details={localTurn.prompt_details || msg.promptDetails} />" in source
    assert "<PromptDisclosure details={msg.turn.prompt_details || messages[i - 1]?.promptDetails} />" in source
    assert "promptDisclosureBody" in source


def test_freeda_turn_avatar_uses_a_blue_glass_frame():
    source = APP.read_text(encoding="utf-8")
    assert "styles.foldAvatarFrame" in source
    assert "foldAvatarFrame: { width: 38, height: 38" in source
    assert "foldAvatar: { width: 30, height: 30, borderRadius: 11 }" in source
