/* gate.py supplies the patched driver functions. Run callbacks synchronously
 * inside firmware submission or at the wait, without a clock or hardware.
 */
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t s32;
typedef unsigned int uint;
#define ETH_ALEN 6
#define WLAN_EID_VENDOR_SPECIFIC 221
#define is_broadcast_ether_addr(a) (!memcmp(a, "\xff\xff\xff\xff\xff\xff", 6))
#define is_valid_ether_addr(a) (!((a)[0] & 1) && memcmp(a, "\0\0\0\0\0\0", 6))
#define le16_to_cpu(n) (n)
#define le32_to_cpu(n) (n)
#define cpu_to_le32(n) (n)
#define ieee80211_frequency_to_channel(f) (((f) - 2407) / 5)
#define set_bit(i, p) (*(p) |= 1UL << (i))
#define test_bit(i, p) (!!(*(p) & (1UL << (i))))
#define clear_bit(i, p) (*(p) &= ~(1UL << (i)))
#define reinit_completion(p) (*(p) = 0)
#define complete(p) (++*(p))
#define jiffies 0
#define jiffies_to_msecs(n) (n)
#define msecs_to_jiffies(n) (n)

enum { BRCMF_E_ACTION_FRAME_COMPLETE, BRCMF_E_ACTION_FRAME_OFF_CHAN_COMPLETE };
enum { BRCMF_E_STATUS_SUCCESS, BRCMF_E_STATUS_NO_ACK, OTHER_ERROR, NO_EVENT, SUBMIT_ERROR };
enum { P2PAPI_BSSCFG_PRIMARY, P2PAPI_BSSCFG_DEVICE };
enum { BRCMF_VIF_STATUS_CONNECTING = 0, BRCMF_SCAN_STATUS_BUSY = 0 };
struct brcmf_event_msg { int event_code, status; };
struct brcmf_fil_action_frame_le { u8 da[6]; u16 len; u8 data[32]; };
struct brcmf_fil_af_params_le { u32 channel, dwell_time; struct brcmf_fil_action_frame_le action_frame; };
struct afx_hdl { u8 tx_dst_addr[6]; u32 peer_listen_chan, peer_chan, my_listen_chan; };
struct vif { unsigned long sme_state; struct { int probe_req_ie_len; } saved_ie; };
struct brcmf_p2p_info {
    struct brcmf_cfg80211_info *cfg;
    unsigned long status;
    struct { struct vif *vif; } bss_idx[2];
    struct { u32 center_freq; } remain_on_channel;
    struct afx_hdl afx_hdl;
    u32 af_sent_channel, af_tx_sent_jiffies;
    int next_af_subtype, send_af_done, wait_next_af;
    bool wait_for_offchan_complete, gon_req_action, block_gon_req_tx;
};
struct brcmf_cfg80211_info { struct brcmf_p2p_info p2p; struct brcmf_pub *pub; unsigned long scan_status; };
struct brcmf_pub { struct brcmf_cfg80211_info *config; };
struct brcmf_if { struct brcmf_pub *drvr; };

#define brcmf_dbg(...) ((void)0)
#define bphy_err(driver, ...) do { (void)(driver); if (0) fprintf(stderr, __VA_ARGS__); } while (0)
#define brcmf_p2p_print_actframe(...) ((void)0)
#define brcmf_p2p_pub_af_tx(...) 0
#define brcmf_p2p_af_searching_channel(...) 0
#define brcmf_p2p_discover_listen(...) (-1)
#define brcmf_set_mpc(...) ((void)0)
#define brcmf_abort_scanning(...) ((void)0)
#define brcmf_notify_escan_complete(...) ((void)0)
#define brcmf_p2p_check_dwell_overflow(time, start) ((void)(time), (void)(start), false)
#define brcmf_p2p_stop_wait_next_action_frame(cfg) (++aborts)
#define brcmf_fil_bsscfg_data_set(...) submit()
#define wait_for_completion_timeout(done, ms) wait_for_tx(done, ms)

static int submits, aborts, delay, timed_out, waits;
static int submit(void);
static void msleep(int ms);
static unsigned long wait_for_tx(int *done, int ms);
#include "driver.h"

static struct brcmf_cfg80211_info cfg;
static struct brcmf_pub pub = { &cfg };
static struct brcmf_if iface = { &pub };
static struct vif primary;
static struct brcmf_fil_af_params_le frame;
static int failures;
static const char *scenario;
static int result;
static bool expire_at_tx, missing_off, immediate_off, first_wait, delivered_off;
static bool early, expire_during_submit, stale_event, expect_offchan;
static bool expire_after_tx;

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "%s (line %d) failed: %s\n", scenario, __LINE__, #expr); \
    ++failures; \
} } while (0)

static void event(int code, int status)
{
    struct brcmf_event_msg msg = {code, status};
    brcmf_p2p_notify_action_tx_complete(&iface, &msg, NULL);
}

static void tx_status(void)
{
    bool ack = result == BRCMF_E_STATUS_SUCCESS;
    if (expire_at_tx)
        clear_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &cfg.p2p.status);
    event(BRCMF_E_ACTION_FRAME_COMPLETE, result);
    if (expire_after_tx)
        clear_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &cfg.p2p.status);
    CHECK(test_bit(BRCMF_P2P_STATUS_ACTION_TX_COMPLETED, &cfg.p2p.status) == ack);
    CHECK(test_bit(BRCMF_P2P_STATUS_ACTION_TX_NOACK, &cfg.p2p.status) == !ack);
    if ((stale_event && !missing_off) || immediate_off) {
        event(BRCMF_E_ACTION_FRAME_OFF_CHAN_COMPLETE, 0);
        delivered_off = immediate_off;
    }
}

static void msleep(int ms)
{
    if (ms == 50) /* Listen expires during the driver's pre-send connection delay. */
        clear_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &cfg.p2p.status);
    delay += ms;
}

static int submit(void)
{
    ++submits;
    first_wait = true;
    delivered_off = false;
    if (result == SUBMIT_ERROR)
        return -EIO;
    if (stale_event) {
        event(BRCMF_E_ACTION_FRAME_OFF_CHAN_COMPLETE, 0);
        CHECK(!cfg.p2p.send_af_done);
    }
    if (expire_during_submit)
        clear_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &cfg.p2p.status);
    if (early)
        tx_status();
    return 0;
}

static unsigned long wait_for_tx(int *done, int ms)
{
    ++waits;
    if (first_wait) {
        CHECK(ms == 2000);
        first_wait = false;
        if (!early && result != NO_EVENT)
            tx_status();
    } else {
        CHECK(expect_offchan && ms == 1980);
    }
    /* Only advance the simulated firmware when the caller is blocked. */
    if (!*done && expect_offchan && !missing_off && !delivered_off) {
        event(BRCMF_E_ACTION_FRAME_OFF_CHAN_COMPLETE, 0);
        delivered_off = true;
    }
    if (!*done) {
        timed_out += ms;
        return 0;
    }
    --*done;
    return ms - 20;
}

enum when { AT_WAIT, AT_SUBMIT };
enum wake { TX, OFFCHAN, NONE };

static void send_case(const char *name, int status, enum when when, enum wake wake, int sleep_ms)
{
    scenario = name;
    result = status;
    early = when == AT_SUBMIT;
    expect_offchan = wake == OFFCHAN;
    submits = aborts = delay = timed_out = waits = 0;
    bool ack = brcmf_p2p_send_action_frame(&iface, &frame);
    CHECK(ack == (status == BRCMF_E_STATUS_SUCCESS));
    CHECK((waits > 0) == (status != SUBMIT_ERROR));
    CHECK(delivered_off == (expect_offchan && !missing_off));
    CHECK(timed_out == (missing_off ? 1980 : wake == NONE && waits ? 2000 : 0));
    CHECK(aborts == (status == OTHER_ERROR || (status == BRCMF_E_STATUS_NO_ACK && expect_offchan)));
    CHECK(submits == 1);
    CHECK(delay == sleep_ms);
    int pending = cfg.p2p.send_af_done;
    CHECK(!pending || stale_event);
    event(BRCMF_E_ACTION_FRAME_OFF_CHAN_COMPLETE, 0);
    event(BRCMF_E_ACTION_FRAME_COMPLETE, BRCMF_E_STATUS_SUCCESS);
    CHECK(cfg.p2p.send_af_done == pending);
    CHECK(!(cfg.p2p.status & ~(1UL << BRCMF_P2P_STATUS_DISCOVER_LISTEN)));
}

int main(void)
{
    struct brcmf_p2p_info *p = &cfg.p2p;
    p->cfg = &cfg;
    p->bss_idx[0].vif = &primary;
    p->remain_on_channel.center_freq = 2412;
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    const struct brcmf_fil_action_frame_le unicast = {
        {2, 0, 0, 0, 0, 1}, 15, {127,24,254,52,0,0,0,0,221,5,24,254,52,4,1}
    };
    frame.action_frame = unicast;
    frame.channel = 1;
    send_case("offline peer", BRCMF_E_STATUS_NO_ACK, AT_WAIT, TX, 0);
    p->wait_for_offchan_complete = true;
    send_case("early success", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, TX, 0);
    send_case("early NO_ACK", BRCMF_E_STATUS_NO_ACK, AT_SUBMIT, TX, 0);
    send_case("ordinary success", BRCMF_E_STATUS_SUCCESS, AT_WAIT, TX, 0);
    /* The radio was listening at TX completion. A later listen expiry
     * cannot turn that send into off-channel work.
     */
    expire_after_tx = true;
    send_case("expiry after TX", BRCMF_E_STATUS_SUCCESS, AT_WAIT, TX, 0);
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    send_case("expiry after early TX", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, TX, 0);
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    send_case("expiry after NO_ACK", BRCMF_E_STATUS_NO_ACK, AT_WAIT, TX, 0);
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    frame.channel = 6;
    send_case("expiry after off-channel TX", BRCMF_E_STATUS_SUCCESS, AT_WAIT, OFFCHAN, 0);
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    frame.channel = 1;
    expire_after_tx = false;
    send_case("other error", OTHER_ERROR, AT_WAIT, OFFCHAN, 0);
    send_case("submission rejected", SUBMIT_ERROR, AT_SUBMIT, NONE, 0);
    send_case("missing event", NO_EVENT, AT_WAIT, NONE, 0);

    stale_event = true;
    send_case("late off-channel event", BRCMF_E_STATUS_SUCCESS, AT_WAIT, TX, 0);
    send_case("late event with NO_ACK", BRCMF_E_STATUS_NO_ACK, AT_SUBMIT, TX, 0);
    send_case("late event without TX status", NO_EVENT, AT_WAIT, NONE, 0);
    stale_event = false;

    frame.channel = 6;
    send_case("off-channel early success", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, OFFCHAN, 0);
    send_case("off-channel NO_ACK", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 0);
    immediate_off = true;
    send_case("both events during submit", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, OFFCHAN, 0);
    immediate_off = false;
    missing_off = true;
    send_case("lost cleanup event", BRCMF_E_STATUS_SUCCESS, AT_WAIT, OFFCHAN, 0);
    /* An untagged event before TX may belong to an earlier send.
     * Keep the timeout if the current send never receives cleanup.
     */
    stale_event = true;
    send_case("untagged cleanup before TX only", BRCMF_E_STATUS_SUCCESS, AT_WAIT, OFFCHAN, 0);
    stale_event = false;
    missing_off = false;
    frame.channel = 0;
    send_case("unspecified channel", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 0);
    frame.channel = 1;
    expire_during_submit = true;
    /* The previous send required an off-channel event. This listen
     * expires before actframe returns. Firmware reports success first
     * and the off-channel event about 200 ms later on a Zero WH.
     */
    p->wait_for_offchan_complete = true;
    send_case("expiry with early TX", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, OFFCHAN, 0);
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    p->wait_for_offchan_complete = true;
    send_case("expiry before TX", BRCMF_E_STATUS_SUCCESS, AT_WAIT, OFFCHAN, 0);
    expire_during_submit = false;
    p->wait_for_offchan_complete = false;
    send_case("inactive early success", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, OFFCHAN, 0);
    send_case("inactive listen", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 0);
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    expire_during_submit = true;
    send_case("expiry with NO_ACK", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 0);
    expire_during_submit = false;
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    expire_at_tx = true;
    send_case("expiry just before callback", BRCMF_E_STATUS_SUCCESS, AT_WAIT, OFFCHAN, 0);
    expire_at_tx = false;
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);
    primary.sme_state = 1;
    send_case("expiry before submit", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 50);
    primary.sme_state = 0;
    set_bit(BRCMF_P2P_STATUS_DISCOVER_LISTEN, &p->status);

    memset(frame.action_frame.da, 255, 6);
    send_case("broadcast", BRCMF_E_STATUS_NO_ACK, AT_WAIT, TX, 0);
    p->wait_for_offchan_complete = true;
    send_case("broadcast success", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, OFFCHAN, 0);
    send_case("other broadcast error", OTHER_ERROR, AT_WAIT, OFFCHAN, 0);
    memset(frame.action_frame.da, 0, 6);
    send_case("zero destination", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 0);
    frame.action_frame.da[0] = 1;
    send_case("multicast", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 0);
    frame.action_frame = unicast;
    frame.action_frame.len = 14;
    send_case("short element", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 40);
    for (int i = 8; i <= 13; ++i) {
        frame.action_frame = unicast;
        frame.action_frame.data[i]++;
        send_case("wrong vendor element", BRCMF_E_STATUS_NO_ACK, AT_WAIT, OFFCHAN, 40);
    }
    p->wait_for_offchan_complete = true;
    send_case("wrong element early success", BRCMF_E_STATUS_SUCCESS, AT_SUBMIT, OFFCHAN, 40);
    frame.action_frame = unicast;
    frame.action_frame.data[14] = 2;
    send_case("v2 unicast", BRCMF_E_STATUS_NO_ACK, AT_WAIT, TX, 0);

    /* A regular Wi-Fi Direct action still takes the full retry path. */
    scenario = "P2P action";
    frame.action_frame = (struct brcmf_fil_action_frame_le){
        {2, 0, 0, 0, 0, 1}, 7, {127, 0x50, 0x6f, 0x9a, 9, 0, 0}
    };
    result = BRCMF_E_STATUS_NO_ACK;
    expect_offchan = true;
    submits = delay = aborts = 0;
    CHECK(!brcmf_p2p_send_action_frame(&iface, &frame));
    CHECK(submits == 5 && aborts == 5 && delay == 200);
    CHECK(p->status == (1UL << BRCMF_P2P_STATUS_DISCOVER_LISTEN));
    if (!failures)
        puts("Gate completion checks passed");
    return failures != 0;
}
