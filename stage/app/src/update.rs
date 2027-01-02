use serde_json::{json, Value};
use std::time::Duration;

pub const CURRENT_VERSION: &str = "2.0.0";
const RELEASES_API: &str = "https://api.github.com/repos/placson07/scribe/releases/latest";
const RELEASES_PAGE: &str = "https://github.com/placson07/scribe/releases/latest";

fn version_key(value: &str) -> (u64, u64, u64) {
    let trimmed = value.trim().trim_start_matches(['v', 'V']);
    let mut nums = [0u64; 3];
    for (idx, part) in trimmed.split('.').take(3).enumerate() {
        let digits: String = part.chars().take_while(|c| c.is_ascii_digit()).collect();
        nums[idx] = digits.parse().unwrap_or(0);
    }
    (nums[0], nums[1], nums[2])
}

pub fn check_for_update() -> Value {
    let latest_msg = "You are on the latest version.";
    let agent = ureq::AgentBuilder::new()
        .timeout(Duration::from_secs(8))
        .build();
    let mut req = agent
        .get(RELEASES_API)
        .set("User-Agent", &format!("Scribe/{CURRENT_VERSION}"))
        .set("Accept", "application/vnd.github+json");
    if let Some(tok) = std::env::var("GH_TOKEN")
        .ok()
        .filter(|s| !s.is_empty())
        .or_else(|| std::env::var("GITHUB_TOKEN").ok().filter(|s| !s.is_empty()))
    {
        req = req.set("Authorization", &format!("Bearer {tok}"));
    }

    let Ok(resp) = req.call() else {
        return json!({
            "current": CURRENT_VERSION,
            "latest": CURRENT_VERSION,
            "update": false,
            "url": "",
            "message": latest_msg,
        });
    };
    let Ok(data) = resp.into_json::<Value>() else {
        return json!({
            "current": CURRENT_VERSION,
            "latest": CURRENT_VERSION,
            "update": false,
            "url": "",
            "message": latest_msg,
        });
    };
    if data.get("draft").and_then(Value::as_bool) == Some(true)
        || data.get("prerelease").and_then(Value::as_bool) == Some(true)
    {
        return json!({
            "current": CURRENT_VERSION,
            "latest": CURRENT_VERSION,
            "update": false,
            "url": "",
            "message": latest_msg,
        });
    }
    let tag = data
        .get("tag_name")
        .and_then(Value::as_str)
        .unwrap_or(CURRENT_VERSION);
    let newer = version_key(CURRENT_VERSION) < version_key(tag);
    let page = data
        .get("html_url")
        .and_then(Value::as_str)
        .unwrap_or(RELEASES_PAGE);
    if !newer {
        json!({
            "current": CURRENT_VERSION,
            "latest": tag.trim_start_matches(['v', 'V']),
            "update": false,
            "url": "",
            "message": latest_msg,
        })
    } else {
        json!({
            "current": CURRENT_VERSION,
            "latest": tag.trim_start_matches(['v', 'V']),
            "update": true,
            "url": page,
            "message": format!("Version {tag} is available."),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compares_semver_tags() {
        assert!(version_key("v2.0.0") < version_key("v2.0.1"));
        assert!(version_key("1.9.9") < version_key("v2.0.0"));
        assert_eq!(version_key("v2.0.0-beta"), (2, 0, 0));
    }
}
