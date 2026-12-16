//! Replacements of the object a test exercises.
use super::{SubjectCall, SubjectReplacement, TestFunction};
use ruff_text_size::Ranged;

/// The replacements of a production object or class that the test exercises
/// afterwards through another method.
pub fn stubbed_subjects<'t, 'a>(test: &'t TestFunction<'a>) -> Vec<&'t SubjectReplacement<'a>> {
    test.replacements
        .iter()
        .filter(|replacement| {
            test.subject_calls.iter().any(|call| {
                call.start > replacement.node.start()
                    && on_subject(replacement, call)
                    && !replaced(test, call)
            })
        })
        .collect()
}

/// A replacement on an instance needs a call on that name; one on a class, a
/// call on the class or any of its instances.
fn on_subject(replacement: &SubjectReplacement<'_>, call: &SubjectCall<'_>) -> bool {
    call.class == replacement.class
        && (replacement.receiver.is_none() || call.receiver == replacement.receiver)
}

/// Whether the test itself replaced the method this call reaches.
fn replaced(test: &TestFunction<'_>, call: &SubjectCall<'_>) -> bool {
    test.replacements.iter().any(|replacement| {
        on_subject(replacement, call) && replacement.chain.first() == Some(&call.method)
    })
}
