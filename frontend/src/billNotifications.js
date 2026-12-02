import { Capacitor } from "@capacitor/core";
import { LocalNotifications } from "@capacitor/local-notifications";

function localDate(dateString, hour = 9) {
  const [year, month, day] = String(dateString)
    .slice(0, 10)
    .split("-")
    .map(Number);

  return new Date(year, month - 1, day, hour, 0, 0, 0);
}

function notificationId(billId, dueDate, type) {
  const input = `${billId}|${dueDate}|${type}`;
  let hash = 2166136261;

  for (let i = 0; i < input.length; i++) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }

  return (hash >>> 0) & 0x7fffffff || 1;
}

async function hasNotificationPermission() {
  let permission = await LocalNotifications.checkPermissions();

  if (permission.display !== "granted") {
    permission = await LocalNotifications.requestPermissions();
  }

  return permission.display === "granted";
}

export async function syncBillNotifications(bills) {
  if (!Capacitor.isNativePlatform()) {
    return { scheduled: 0, platform: "web" };
  }

  const enabledBills = bills.filter(
    (bill) => bill.is_active && bill.phone_reminders_enabled
  );

  const pending = await LocalNotifications.getPending();

  const oldNotifications = pending.notifications.filter(
    (notification) => notification.extra?.source === "othru-bill"
  );

  if (oldNotifications.length) {
    await LocalNotifications.cancel({
      notifications: oldNotifications.map((notification) => ({
        id: notification.id,
      })),
    });
  }

  if (!enabledBills.length) {
    return { scheduled: 0, platform: "native" };
  }

  const permitted = await hasNotificationPermission();

  if (!permitted) {
    return {
      scheduled: 0,
      platform: "native",
      permissionDenied: true,
    };
  }

  const now = new Date();
  const notifications = [];

  for (const bill of enabledBills) {
    const dueDate = String(bill.next_due_date).slice(0, 10);
    const amount = Number(bill.amount).toLocaleString("en-KE", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });

    const reminders = [
      {
        type: "three_day",
        date: new Date(
          localDate(dueDate).getTime() - 3 * 24 * 60 * 60 * 1000
        ),
        title: "Upcoming bill",
        body: `${bill.name}: KES ${amount} is due in 3 days.`,
      },
      {
        type: "due_today",
        date: localDate(dueDate),
        title: "Bill due today",
        body: `${bill.name}: KES ${amount} is due today.`,
      },
    ];

    for (const reminder of reminders) {
      if (reminder.date <= now) continue;

      notifications.push({
        id: notificationId(bill.id, dueDate, reminder.type),
        title: reminder.title,
        body: reminder.body,
        schedule: {
          at: reminder.date,
          allowWhileIdle: true,
        },
        isExactNotification: false,
        extra: {
          source: "othru-bill",
          billId: bill.id,
          dueDate,
          reminderType: reminder.type,
        },
      });
    }
  }

  if (notifications.length) {
    await LocalNotifications.schedule({ notifications });
  }

  return {
    scheduled: notifications.length,
    platform: "native",
  };
}
