import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("repano_global_discount_form_totals", {
    steps: () => [
        {
            content: "Net amount row in the totals",
            trigger: ".o_field_account-tax-totals-field tr.repano_global_discount_base:contains('Net Amount')",
        },
        {
            content: "Discount row with its percentage",
            trigger: ".o_field_account-tax-totals-field tr.repano_global_discount:contains('Global Discount (15%')",
        },
        {
            content: "First subtotal renamed",
            trigger: ".o_field_account-tax-totals-field label:contains('Subtotal (net)')",
        },
    ],
});
