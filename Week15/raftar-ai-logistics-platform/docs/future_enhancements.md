# Future enhancements

In order of value for the money and effort, based on what the impact evaluation and the live tests showed.

## Next (before or during the A/B test)

1. **Order pairing in the live dispatcher.** The impact evaluation's main saving comes from giving a rider still at the hub a second order going the same way (drops within 1 km, at most 2 extra minutes for the first customer). The live dispatcher still sends one order per rider. Add it as a second pass after the Hungarian match: for each new order, look for an assigned rider at the same hub who has not left and whose drop is close; push a second job and a two-stop path.
2. **Real data back into the models.** Every model was trained on simulated orders. Re-train ETA, prep time and COD risk on the first 4–6 weeks of real orders, re-tune the conformal ETA correction, and compare against the current versions before switching.
3. **Login and roles.** The demo has no authentication. Riders, ops staff and customers need separate access: riders only to their own socket, customers only to their own order (a signed link), ops to everything.
4. **Address confirmation before dispatch.** When the geocoder's confidence is low, ask the customer to confirm the pin (WhatsApp location or a map tap) before a rider is sent.
5. **COD outcome logging.** Record what every flagged customer did (confirmed, prepaid, cancelled, refused anyway). That replaces the biggest guess in the savings estimate (30–70% of flagged refusals stopped).

## Scale and reliability

6. **Move the event stream to Kafka when the fleet grows.** Redis handles 800 riders easily (8 MB, 80 pings a second, ping round trip p95 79 ms). At about ten times that, move the event stream and position history to Kafka; keep Redis for live state.
7. **More than one dispatcher.** Today one dispatcher runs every 2 seconds. For many cities, split by hub with a Redis lock per hub, so dispatchers can run side by side.
8. **Redis persistence and failover.** The demo keeps no Redis snapshot. In production, use a replica with Sentinel (or a managed Redis), and rebuild live state from the event stream after a restart.
9. **Alerts.** Prometheus alert rules for order-to-rider p95 above 5 s, waiting orders above a threshold per hub, rider pings dropping, and the API or dispatcher going down.

## Better decisions

10. **Repositioning with the real demand forecast.** The PPO policy was trained with a nearly perfect 40-minute forecast. Retrain it with the Day 2 demand model's forecast, add rain warnings from a weather API (it cannot help in sudden rain today), and cover all 15 hubs instead of 6.
11. **Surge handling in rain.** When every hub is short of riders, repositioning cannot help. Widen quoted ETAs, offer a delivery fee bump to bring more riders online, and slow down new order intake at the worst hubs.
12. **Rider fairness in dispatch.** Day 3 measured earnings spread across riders. Add it to the dispatch cost so that free riders who have earned least today get a small preference.
13. **Multi-drop routes for scheduled orders.** Day 3's OR-Tools routes (up to 3 stops, 25 kg) suit scheduled and bulk orders better than instant ones. Use them for next-day and time-slot deliveries.

## Product

14. **Rider mobile app.** The rider screen is a web page. A native app needs background location, offline queueing of pings, and battery-friendly ping intervals (slower while waiting at the hub).
15. **Customer notifications.** Push the ETA range and "rider is 2 minutes away" by SMS or WhatsApp, not only on the tracking page.
16. **Urdu script and voice.** The chat agent answers in Roman Urdu and English. Many customers would prefer Urdu script or voice notes; the grounding check would need to support them.
