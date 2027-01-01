"""Tests for aida.ui.qt.profiles_dialog.ProfilesDialog (U2) — same "never
calls exec(), construct + mutate + read back" philosophy as
test_settings_dialog.py, plus config-persistence and bridge-signal checks
mirroring test_mcp_management_dialog.py's pattern.
"""

from __future__ import annotations

import keyring
from keyring.backend import KeyringBackend

from aida.config import secrets
from aida.config.settings import (
    EmbeddingProfile,
    ProviderProfile,
    load_providers_config,
    load_settings,
)
from aida.providers.profiles import ProfileValidation
from aida.ui.qt._qt import QMessageBox
from aida.ui.qt.bridge import ChatBridge
from aida.ui.qt.profiles_dialog import (
    EmbeddingProfileFormDialog,
    ProfilesDialog,
    ProviderProfileFormDialog,
)
from tests.ui._qt_test_utils import save_settings


class _InMemoryKeyring(KeyringBackend):
    """Same in-process fake as tests/test_secrets.py — never touches a real
    OS keychain, reproducible in headless CI."""

    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):  # noqa: D102
        return self._store.get((service, username))

    def set_password(self, service, username, password):  # noqa: D102
        self._store[(service, username)] = password

    def delete_password(self, service, username):  # noqa: D102
        self._store.pop((service, username), None)


def _use_memory_keyring(monkeypatch):
    backend = _InMemoryKeyring()
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    monkeypatch.setattr(keyring, "set_password", backend.set_password)
    monkeypatch.setattr(keyring, "get_password", backend.get_password)
    monkeypatch.setattr(keyring, "delete_password", backend.delete_password)
    return backend


# --- ProviderProfileFormDialog -----------------------------------------------


def test_provider_profile_form_seeds_fields_when_editing(qapp):
    profile = ProviderProfile(
        name="argo-claude",
        kind="anthropic",
        base_url="https://apps.inside.anl.gov/argoapi/",
        model="claude-sonnet",
        secret_ref="argo-claude",
        capability_notes="cloud model",
        max_tokens=8192,
        temperature=0.3,
        usd_per_m_input=3.0,
        usd_per_m_output=15.0,
        supports_vision=True,
        context_window=200_000,
    )
    dialog = ProviderProfileFormDialog(profile=profile)

    assert dialog._name_edit.isReadOnly()
    assert dialog._name_edit.text() == "argo-claude"
    assert dialog._kind_combo.currentText() == "anthropic"
    assert dialog._base_url_edit.text() == profile.base_url
    assert dialog._model_edit.text() == "claude-sonnet"
    assert dialog._max_tokens_row.value() == 8192
    assert dialog._temperature_row.value() == 0.3
    assert dialog._usd_input_row.value() == 3.0
    assert dialog._usd_output_row.value() == 15.0
    assert dialog._supports_vision_checkbox.isChecked()
    assert dialog._context_window_row.value() == 200_000


def test_max_tokens_and_context_window_tooltips_explain_the_difference(qapp):
    """A user setting max_tokens to their model's full context size (the
    exact real-world mix-up `aida doctor`'s max_tokens_vs_context_window
    check exists for) is the failure this tooltip is meant to head off —
    and it has to actually be visible: the row's checkbox + spin box fill
    its whole paintable area, so the tooltip must reach both children, not
    just sit unreachable on the row's own QWidget (see
    `_OptionalNumberRow.setToolTip`)."""
    dialog = ProviderProfileFormDialog()

    max_tokens_tip = dialog._max_tokens_row.toolTip()
    assert "output" in max_tokens_tip.lower()
    assert max_tokens_tip == dialog._max_tokens_row._checkbox.toolTip()
    assert max_tokens_tip == dialog._max_tokens_row._spin.toolTip()

    context_window_tip = dialog._context_window_row.toolTip()
    assert "total context window" in context_window_tip.lower()
    assert context_window_tip == dialog._context_window_row._checkbox.toolTip()
    assert context_window_tip == dialog._context_window_row._spin.toolTip()

    assert max_tokens_tip != context_window_tip


def test_provider_profile_form_optional_fields_default_unchecked_when_adding(qapp):
    dialog = ProviderProfileFormDialog()
    assert dialog._max_tokens_row.value() is None
    assert dialog._temperature_row.value() is None
    assert dialog._usd_input_row.value() is None
    assert dialog._usd_output_row.value() is None
    assert not dialog._supports_vision_checkbox.isChecked()
    assert dialog._context_window_row.value() is None


def test_provider_profile_form_result_profile_reflects_edited_fields(qapp):
    dialog = ProviderProfileFormDialog()
    dialog._name_edit.setText("local")
    dialog._kind_combo.setCurrentText("openai_compat")
    dialog._model_edit.setText("llama3")
    dialog._max_tokens_row._checkbox.setChecked(True)
    dialog._max_tokens_row._spin.setValue(4096)
    dialog._supports_vision_checkbox.setChecked(True)
    dialog._context_window_row._checkbox.setChecked(True)
    dialog._context_window_row._spin.setValue(128_000)

    profile = dialog.result_profile()
    assert profile.name == "local"
    assert profile.kind == "openai_compat"
    assert profile.model == "llama3"
    assert profile.max_tokens == 4096
    assert profile.temperature is None  # left unchecked -> None, not 0.0
    assert profile.supports_vision is True
    assert profile.context_window == 128_000
    # No secret typed and no ref typed: a keyless local endpoint, recorded
    # as having no secret at all rather than claiming one under its own
    # name that `aida doctor` would then report missing.
    assert profile.secret_ref is None


def test_provider_profile_form_secret_ref_can_be_overridden(qapp):
    dialog = ProviderProfileFormDialog()
    dialog._name_edit.setText("local")
    dialog._secret_ref_edit.setText("custom-ref")
    assert dialog.result_profile().secret_ref == "custom-ref"


def test_provider_profile_form_blank_secret_ref_with_a_typed_secret_uses_the_name(qapp):
    """A secret was typed but not given a name of its own — the profile's
    name is the key `_on_add_provider` stores it under, so that is what has
    to be recorded. Only the no-ref/no-secret combination means "keyless"."""
    dialog = ProviderProfileFormDialog()
    dialog._name_edit.setText("argo")
    dialog._secret_value_edit.setText("sk-whatever")
    assert dialog.result_profile().secret_ref == "argo"


def test_provider_profile_form_keyless_local_endpoint_records_no_secret_ref(qapp):
    """The regression this guards: a GUI-created local Ollama profile used
    to get `secret_ref = <profile name>` for a secret that was never
    stored, so `aida doctor` reported a permanent
    `[FAIL] secret_headless:<name>` on a working install."""
    dialog = ProviderProfileFormDialog()
    dialog._name_edit.setText("ollama-local")
    dialog._base_url_edit.setText("http://localhost:11434/v1")
    dialog._model_edit.setText("llama3")
    # `None` is what makes doctor's `_check_secrets_non_interactive` skip
    # the profile instead of reporting a missing secret — see
    # tests/test_doctor.py::test_secret_check_skips_profile_with_no_secret_ref.
    assert dialog.result_profile().secret_ref is None


def test_provider_profile_form_secret_value_blank_by_default(qapp):
    profile = ProviderProfile(name="argo-claude", kind="anthropic", secret_ref="argo-claude")
    dialog = ProviderProfileFormDialog(profile=profile)
    # An existing secret is never read back into the field — blank means
    # "keep whatever is already in the keychain".
    assert dialog.secret_value() == ""


def test_provider_profile_form_rejects_a_blank_name(qapp, monkeypatch):
    dialog = ProviderProfileFormDialog()
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(True))
    dialog._on_accept()
    assert warned == [True]


# --- EmbeddingProfileFormDialog -----------------------------------------------


def test_embedding_profile_form_seeds_fields_when_editing(qapp):
    profile = EmbeddingProfile(
        name="local-embed", kind="openai_compat", model="nomic-embed", base_url="http://x"
    )
    dialog = EmbeddingProfileFormDialog(profile=profile)
    assert dialog._name_edit.isReadOnly()
    assert dialog._model_edit.text() == "nomic-embed"
    assert dialog._base_url_edit.text() == "http://x"


def test_embedding_profile_form_result_profile(qapp):
    dialog = EmbeddingProfileFormDialog()
    dialog._name_edit.setText("local-embed")
    dialog._model_edit.setText("nomic-embed")
    profile = dialog.result_profile()
    assert profile.name == "local-embed"
    assert profile.model == "nomic-embed"
    # Same rule as the provider form: blank ref + no typed secret means a
    # keyless endpoint (a local embedding model), not a secret named after
    # the profile.
    assert profile.secret_ref is None


def test_embedding_profile_form_blank_secret_ref_with_a_typed_secret_uses_the_name(qapp):
    dialog = EmbeddingProfileFormDialog()
    dialog._name_edit.setText("argo-embed")
    dialog._secret_value_edit.setText("sk-whatever")
    assert dialog.result_profile().secret_ref == "argo-embed"


# --- ProfilesDialog: config CRUD (no bridge needed) --------------------------


def test_dialog_lists_configured_provider_profiles(qapp, aida_home):
    settings = load_settings()
    settings.providers.profiles["argo-claude"] = ProviderProfile(
        name="argo-claude", kind="anthropic", model="claude-x"
    )
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)
    assert dialog._provider_list.count() == 1
    assert "argo-claude" in dialog._provider_list.item(0).text()


def test_dialog_with_no_profiles_is_empty(qapp, aida_home):
    dialog = ProfilesDialog(load_settings(), None)
    assert dialog._provider_list.count() == 0
    assert "no profile selected" in dialog._provider_details_label.text()


def test_add_provider_profile_persists_to_settings_and_disk(qapp, aida_home, monkeypatch):
    _use_memory_keyring(monkeypatch)
    settings = load_settings()
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    form = ProviderProfileFormDialog()
    form._name_edit.setText("argo-claude")
    form._kind_combo.setCurrentText("anthropic")
    form._model_edit.setText("claude-sonnet")
    monkeypatch.setattr(
        ProviderProfileFormDialog, "exec", lambda self: 1
    )  # QDialog.DialogCode.Accepted
    monkeypatch.setattr("aida.ui.qt.profiles_dialog.ProviderProfileFormDialog", lambda **kw: form)

    dialog._on_add_provider()

    assert "argo-claude" in settings.providers.profiles
    reloaded = load_providers_config(aida_home)
    assert "argo-claude" in reloaded.profiles
    assert reloaded.profiles["argo-claude"].model == "claude-sonnet"


def test_add_provider_profile_with_secret_value_writes_to_keychain(qapp, aida_home, monkeypatch):
    _use_memory_keyring(monkeypatch)
    settings = load_settings()
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    form = ProviderProfileFormDialog()
    form._name_edit.setText("argo-claude")
    form._secret_value_edit.setText("super-secret-key")
    monkeypatch.setattr("aida.ui.qt.profiles_dialog.ProviderProfileFormDialog", lambda **kw: form)
    monkeypatch.setattr(form.__class__, "exec", lambda self: 1)

    dialog._on_add_provider()

    assert secrets.get_secret("argo-claude") == "super-secret-key"
    # The secret itself never touches providers.yaml.
    reloaded = load_providers_config(aida_home)
    assert "secret_ref" in reloaded.to_dict()["profiles"]["argo-claude"]
    assert "super-secret-key" not in str(reloaded.to_dict())


def test_add_provider_profile_survives_a_locked_keyring(qapp, aida_home, monkeypatch):
    """A KeyringLocked (or any KeyringError) from set_secret must not crash
    the dialog or lose the profile the user just filled in — it should warn
    and still save the profile, matching the guidance in
    aida.config.secrets.describe_keyring_error."""
    from keyring.errors import KeyringLocked

    settings = load_settings()
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    form = ProviderProfileFormDialog()
    form._name_edit.setText("argo-claude")
    form._secret_value_edit.setText("super-secret-key")
    monkeypatch.setattr("aida.ui.qt.profiles_dialog.ProviderProfileFormDialog", lambda **kw: form)
    monkeypatch.setattr(form.__class__, "exec", lambda self: 1)

    def _raise(*a, **k):
        raise KeyringLocked("Failed to unlock the collection!")

    monkeypatch.setattr("aida.ui.qt.profiles_dialog.set_secret", _raise)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))

    dialog._on_add_provider()  # must not raise

    assert len(warned) == 1
    assert "AIDA_SECRET_" in warned[0]
    assert "argo-claude" in settings.providers.profiles
    reloaded = load_providers_config(aida_home)
    assert "argo-claude" in reloaded.profiles


def test_add_provider_profile_rejects_a_duplicate_name(qapp, aida_home, monkeypatch):
    settings = load_settings()
    settings.providers.profiles["argo-claude"] = ProviderProfile(
        name="argo-claude", kind="anthropic"
    )
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    form = ProviderProfileFormDialog()
    form._name_edit.setText("argo-claude")
    monkeypatch.setattr("aida.ui.qt.profiles_dialog.ProviderProfileFormDialog", lambda **kw: form)
    monkeypatch.setattr(form.__class__, "exec", lambda self: 1)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(True))

    dialog._on_add_provider()

    assert warned == [True]
    assert len(settings.providers.profiles) == 1  # not overwritten/duplicated


def test_remove_provider_profile_deletes_it(qapp, aida_home, monkeypatch):
    settings = load_settings()
    settings.providers.profiles["argo-claude"] = ProviderProfile(
        name="argo-claude", kind="anthropic"
    )
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)
    dialog._provider_list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

    dialog._on_remove_provider()

    assert "argo-claude" not in settings.providers.profiles
    assert dialog._provider_list.count() == 0


def test_add_embedding_profile_persists(qapp, aida_home, monkeypatch):
    settings = load_settings()
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    form = EmbeddingProfileFormDialog()
    form._name_edit.setText("local-embed")
    form._model_edit.setText("nomic-embed")
    monkeypatch.setattr("aida.ui.qt.profiles_dialog.EmbeddingProfileFormDialog", lambda **kw: form)
    monkeypatch.setattr(form.__class__, "exec", lambda self: 1)

    dialog._on_add_embedding()

    assert "local-embed" in settings.providers.embedding_profiles
    reloaded = load_providers_config(aida_home)
    assert "local-embed" in reloaded.embedding_profiles


def test_remove_embedding_profile_deletes_it(qapp, aida_home, monkeypatch):
    settings = load_settings()
    settings.providers.embedding_profiles["local-embed"] = EmbeddingProfile(name="local-embed")
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)
    dialog._embedding_list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

    dialog._on_remove_embedding()

    assert "local-embed" not in settings.providers.embedding_profiles


# --- ProfilesDialog: Test button (bridge signal wiring) ----------------------


def test_test_provider_calls_bridge_validate(qapp, loop_thread, aida_home):
    settings = load_settings()
    settings.providers.profiles["argo-claude"] = ProviderProfile(
        name="argo-claude", kind="anthropic"
    )

    bridge = ChatBridge(loop_thread)
    calls = []
    bridge.validate_provider_profile = lambda profile: calls.append(profile.name)
    save_settings(settings)
    dialog = ProfilesDialog(settings, bridge)
    dialog._provider_list.setCurrentRow(0)

    dialog._on_test_provider()

    assert calls == ["argo-claude"]


def test_test_embedding_calls_bridge_validate(qapp, loop_thread, aida_home):
    settings = load_settings()
    settings.providers.embedding_profiles["local-embed"] = EmbeddingProfile(name="local-embed")

    bridge = ChatBridge(loop_thread)
    calls = []
    bridge.validate_embedding_provider_profile = lambda profile: calls.append(profile.name)
    save_settings(settings)
    dialog = ProfilesDialog(settings, bridge)
    dialog._embedding_list.setCurrentRow(0)

    dialog._on_test_embedding()

    assert calls == ["local-embed"]


def test_profile_validated_shows_information_dialog_on_success(qapp, aida_home, monkeypatch):
    settings = load_settings()
    settings.providers.profiles["argo-claude"] = ProviderProfile(
        name="argo-claude", kind="anthropic"
    )
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(True))
    dialog._on_profile_validated(
        "argo-claude", ProfileValidation(name="argo-claude", ok=True, detail="reachable")
    )
    assert shown == [True]


def test_profile_validated_shows_warning_dialog_on_failure(qapp, aida_home, monkeypatch):
    settings = load_settings()
    save_settings(settings)
    dialog = ProfilesDialog(settings, None)

    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(True))
    dialog._on_profile_validated(
        "argo-claude", ProfileValidation(name="argo-claude", ok=False, detail="not reachable")
    )
    assert warned == [True]


def test_dialog_keeps_a_profile_another_window_saved_before_it_opened(qapp, aida_home):
    from aida.config.settings import save_providers_config

    this_window = load_settings()
    other_window = load_settings()
    other_window.providers.profiles["theirs"] = ProviderProfile(
        name="theirs", kind="openai_compat", model="m"
    )
    save_providers_config(other_window.providers)

    dialog = ProfilesDialog(this_window, None)
    this_window.providers.profiles["mine"] = ProviderProfile(
        name="mine", kind="openai_compat", model="m"
    )
    assert dialog._save_providers()

    assert {"theirs", "mine"} <= set(load_providers_config().profiles)


# --- saving while another window saves (L1) -----------------------------------


def test_a_profile_another_window_saves_while_the_dialog_is_open_is_kept(qapp, aida_home):
    """Before L1 the dialog refused to save once the file had changed since
    it opened; now the two windows' edits are merged."""
    from aida.config.settings import save_providers_config

    this_window = load_settings()
    dialog = ProfilesDialog(this_window, None)
    other_window = load_settings()
    other_window.providers.profiles["theirs"] = ProviderProfile(
        name="theirs", kind="openai_compat", model="m"
    )
    save_providers_config(other_window.providers)  # while the dialog is open

    this_window.providers.profiles["mine"] = ProviderProfile(
        name="mine", kind="openai_compat", model="m"
    )
    assert dialog._save_providers()
    assert {"theirs", "mine"} <= set(load_providers_config().profiles)
    assert {"theirs", "mine"} <= set(this_window.providers.profiles)


def _conflicting_model(qapp, aida_home, monkeypatch, button: str):
    from aida.config.settings import save_providers_config

    base = load_settings()
    base.providers.profiles["p"] = ProviderProfile(name="p", kind="openai_compat", model="m0")
    save_settings(base)
    this_window = load_settings()
    dialog = ProfilesDialog(this_window, None)
    other_window = load_settings()
    other_window.providers.profiles["p"].model = "theirs"
    save_providers_config(other_window.providers)

    asked = []

    def _fake_exec(box):
        asked.append(box.text())
        if button == "Cancel":
            box.button(QMessageBox.StandardButton.Cancel).click()
        else:
            next(b for b in box.buttons() if b.text() == button).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", _fake_exec)
    this_window.providers.profiles["p"].model = "mine"
    saved = dialog._save_providers()
    return saved, asked, this_window


def test_the_same_field_changed_in_both_windows_asks_and_keeps_mine(qapp, aida_home, monkeypatch):
    saved, asked, _window = _conflicting_model(qapp, aida_home, monkeypatch, "Keep Mine")
    assert saved
    assert "p: model" in asked[0]
    assert load_providers_config().profiles["p"].model == "mine"


def test_keeping_the_other_windows_value(qapp, aida_home, monkeypatch):
    saved, _asked, window = _conflicting_model(
        qapp, aida_home, monkeypatch, "Keep the Other Window's"
    )
    assert saved
    assert load_providers_config().profiles["p"].model == "theirs"
    assert window.providers.profiles["p"].model == "theirs"


def test_cancelling_a_conflict_drops_the_unsaved_edit(qapp, aida_home, monkeypatch):
    saved, _asked, window = _conflicting_model(qapp, aida_home, monkeypatch, "Cancel")
    assert not saved
    assert load_providers_config().profiles["p"].model == "theirs"
    assert window.providers.profiles["p"].model == "theirs"  # shows the file again


# --- rename and remove (GUI usability pass, step 4) ---------------------------


def _profile_in_a_workspace():
    from aida.config.settings import WorkspaceConfig, WorkspacesConfig

    settings = load_settings()
    settings.providers.profiles["argo"] = ProviderProfile(
        name="argo", kind="openai_compat", model="m"
    )
    settings.workspaces = WorkspacesConfig(
        workspaces={"saxs": WorkspaceConfig(name="saxs", profile="argo")}
    )
    save_settings(settings)
    return settings


def _select(dialog, name):
    for row in range(dialog._provider_list.count()):
        if dialog._provider_list.item(row).text().startswith(name + " "):
            dialog._provider_list.setCurrentRow(row)
            return
    raise AssertionError(name)


def test_renaming_a_profile_rewrites_workspaces_and_records_it(qapp, aida_home, monkeypatch):
    from aida.config.settings import load_workspaces_config

    settings = _profile_in_a_workspace()
    dialog = ProfilesDialog(settings, None)
    _select(dialog, "argo")
    monkeypatch.setattr(
        "aida.ui.qt.profiles_dialog.QInputDialog.getText", lambda *a, **k: ("argo-claude", True)
    )
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, _t, text, *a: told.append(text))
    dialog._on_rename_provider()

    assert "argo-claude" in load_providers_config().profiles
    assert "argo" not in load_providers_config().profiles
    assert load_workspaces_config().workspaces["saxs"].profile == "argo-claude"
    assert dialog.renamed_profiles == {"argo": "argo-claude"}
    assert "workspace saxs (profile)" in told[0]
    assert dialog._selected_provider_name() == "argo-claude"

    # A second rename collapses the chain: the window only knows the first name.
    _select(dialog, "argo-claude")
    monkeypatch.setattr(
        "aida.ui.qt.profiles_dialog.QInputDialog.getText", lambda *a, **k: ("claude", True)
    )
    dialog._on_rename_provider()
    assert dialog.renamed_profiles == {"argo": "claude", "argo-claude": "claude"}


def test_removing_a_profile_says_what_still_uses_it(qapp, aida_home, monkeypatch):
    settings = _profile_in_a_workspace()
    dialog = ProfilesDialog(settings, None)
    _select(dialog, "argo")
    asked = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _p, _t, text, *a: (asked.append(text), QMessageBox.StandardButton.No)[1],
    )
    dialog._on_remove_provider()
    assert "Still used by" in asked[0] and "workspace saxs (profile)" in asked[0]
    assert "argo" in load_providers_config().profiles
