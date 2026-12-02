include!("copier/verification/install_target.rs");

#[verifier::external]
fn host_inputs() -> [&'static [u8]; 3] {
    [
        include_bytes!("../install-tools.sh"),
        include_bytes!("check-copier.py"),
        include_bytes!("../../.github/workflows/dependabot-auto-merge.yml"),
    ]
}
